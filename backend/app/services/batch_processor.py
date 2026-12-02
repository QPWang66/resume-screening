import asyncio
import json
import logging
from datetime import UTC, datetime

from sqlmodel import Session

from app.config import settings
from app.db.engine import engine
from app.domain.errors import LLMUnavailable
from app.domain.redact import redact_pii
from app.domain.usage import TokenUsage
from app.domain.warnings import with_scoring_failed, without_scoring_failed
from app.llm.provider import LLMProvider
from app.llm.registry import NO_PROVIDER, LLMRegistry
from app.llm.tasks import score_resume, summarise_pool
from app.models.candidate import Candidate
from app.models.session import ScreeningSession

logger = logging.getLogger(__name__)


def mark_scoring_failed(candidate) -> None:
    candidate.extraction_warning = with_scoring_failed(candidate.extraction_warning)


def clear_scoring_failed(candidate) -> None:
    candidate.extraction_warning = without_scoring_failed(candidate.extraction_warning)


def _session_totals(session: ScreeningSession) -> TokenUsage:
    return TokenUsage(
        session.total_input_tokens or 0,
        session.total_output_tokens or 0,
        session.total_cache_creation_tokens or 0,
        session.total_cache_read_tokens or 0,
    )


def _store_totals(session: ScreeningSession, totals: TokenUsage) -> None:
    session.total_input_tokens = totals.input_tokens
    session.total_output_tokens = totals.output_tokens
    session.total_cache_creation_tokens = totals.cache_creation_input_tokens
    session.total_cache_read_tokens = totals.cache_read_input_tokens


async def process_session_background(session_id: str, llm: LLMRegistry):
    """
    Runs on the server's own event loop (FastAPI awaits async background tasks there).
    Don't move this to a thread with asyncio.run: the async LLM client's pooled
    connections belong to the server loop, and awaiting them from another loop hangs forever.
    """
    try:
        await _process_session_async(session_id, llm)
    except Exception:
        # Without this the session sits in "processing" forever and the UI spins
        logger.exception("Batch processing crashed for session %s", session_id)
        with Session(engine) as db:
            session = db.get(ScreeningSession, session_id)
            if session:
                session.status = "failed"
                db.add(session)
                db.commit()


async def _process_session_async(session_id: str, llm: LLMRegistry):
    """
    Background task to process all resumes in a session.
    Tracks token usage across all LLM calls.
    """
    logger.info("Starting batch processing for session %s", session_id)

    with Session(engine) as db:
        session = db.get(ScreeningSession, session_id)
        if not session:
            return

        candidates = db.query(Candidate).filter(Candidate.session_id == session_id).all()
        criteria_json = json.loads(session.criteria_json) if session.criteria_json else {}

        # Provider and stamp captured once so a mid-batch config change can't produce a mixed
        # audit trail. No provider: every candidate is marked failed, as before.
        provider: LLMProvider | None
        try:
            provider = llm.provider
        except LLMUnavailable:
            provider = None
        scored_model = llm.audit_stamp
        scored_criteria_version = session.criteria_version

        processed = 0
        qualified = 0
        totals = _session_totals(session)
        semaphore = asyncio.Semaphore(max(1, settings.SCORING_CONCURRENCY))

        async def score_one(candidate_id: str, text: str):
            """Runs concurrently. Only awaits the LLM and returns data: it must
            never touch ORM objects or the DB session."""
            async with semaphore:
                try:
                    if provider is None:
                        raise LLMUnavailable(NO_PROVIDER)
                    result, usage = await score_resume(provider, text, criteria_json)
                    return candidate_id, result, usage
                except Exception as e:
                    logger.error("Failed to score candidate %s: %s", candidate_id, type(e).__name__)
                    return candidate_id, None, TokenUsage.ZERO

        by_id = {c.id: c for c in candidates}
        blind = bool(session.blind_mode)
        tasks = [
            score_one(c.id, redact_pii(c.original_text) if blind else c.original_text)
            for c in candidates
            if c.original_text
        ]

        async def results():
            """Score the first resume alone so it writes the prompt cache (the
            shared system prompt), then run the rest concurrently and read it."""
            if not tasks:
                return
            yield await tasks[0]
            for fut in asyncio.as_completed(tasks[1:]):
                yield await fut

        # All ORM mutation and commits happen here, in a single consumer loop.
        async for candidate_id, result, usage in results():
            candidate = by_id[candidate_id]

            if result is not None:
                try:
                    candidate.passed_dealbreakers = result.passed_dealbreakers
                    candidate.rejection_reason = result.rejection_reason
                    candidate.final_score = result.final_score
                    candidate.one_liner = result.one_liner
                    candidate.category_scores_json = json.dumps(result.category_scores)
                    candidate.strengths_json = json.dumps(result.strengths)
                    candidate.concerns_json = json.dumps(result.concerns)
                    candidate.highlights_json = json.dumps(result.highlights)
                    candidate.processed_at = datetime.now(UTC)
                    candidate.scored_model = scored_model
                    candidate.scored_criteria_version = scored_criteria_version
                    clear_scoring_failed(candidate)
                    processed += 1
                    if candidate.passed_dealbreakers:
                        qualified += 1
                except Exception as e:
                    logger.error("Failed to save result for candidate %s: %s", candidate_id, type(e).__name__)
                    candidate.processed_at = None
                    mark_scoring_failed(candidate)
            else:
                mark_scoring_failed(candidate)

            # Accumulate token usage (including cache stats)
            totals += usage

            # Update progress incrementally
            session.processed_count = processed
            session.qualified_count = qualified
            _store_totals(session, totals)
            db.add(session)
            db.add(candidate)
            db.commit()  # Commit per result so frontend sees progress

        # Pool insights: one extra call; failure must never fail the batch
        scored = [c for c in candidates if c.processed_at is not None]
        if scored and provider is not None:
            try:
                pool = [
                    {
                        "score": c.final_score,
                        "passed_dealbreakers": c.passed_dealbreakers,
                        "one_liner": c.one_liner,
                        "concerns": json.loads(c.concerns_json) if c.concerns_json else [],
                    }
                    for c in scored
                ]
                insights, usage = await summarise_pool(provider, criteria_json, pool)
                if insights.summary:
                    session.insights_json = json.dumps(insights.model_dump())
                totals += usage
                _store_totals(session, totals)
            except Exception as e:
                logger.error("Pool insights failed for session %s: %s", session_id, type(e).__name__)

        session.status = "completed"
        db.add(session)
        db.commit()

        # Log with cache savings info
        logger.info(
            "Completed batch processing for session %s. Tokens: %s in, %s out. "
            "Cache: %s created, %s read (saved)",
            session_id,
            totals.input_tokens,
            totals.output_tokens,
            totals.cache_creation_input_tokens,
            totals.cache_read_input_tokens,
        )
