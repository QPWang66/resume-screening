import asyncio
import json
import logging
from datetime import UTC, datetime

from sqlmodel import Session

from app.config import settings
from app.database import engine
from app.models.candidate import Candidate
from app.models.session import ScreeningSession
from app.services.llm.client import llm_client
from app.services.llm.insights import generate_pool_insights
from app.services.llm.scoring import score_resume
from app.services.redact import redact_pii

logger = logging.getLogger(__name__)

SCORING_FAILED_WARNING = "AI scoring failed. Re-run screening to retry."


def mark_scoring_failed(candidate) -> None:
    """Keep a real extraction warning (OCR etc.) and add the scoring failure after it."""
    existing = candidate.extraction_warning
    if existing and SCORING_FAILED_WARNING not in existing:
        candidate.extraction_warning = f"{existing} {SCORING_FAILED_WARNING}"
    else:
        candidate.extraction_warning = existing or SCORING_FAILED_WARNING


def clear_scoring_failed(candidate) -> None:
    """Remove only the scoring-failure warning; other extraction warnings stay."""
    existing = candidate.extraction_warning
    if existing and SCORING_FAILED_WARNING in existing:
        rest = existing.replace(SCORING_FAILED_WARNING, "").strip()
        candidate.extraction_warning = rest or None


async def process_session_background(session_id: str):
    """
    Runs on the server's own event loop (FastAPI awaits async background tasks there).
    Don't move this to a thread with asyncio.run: the shared async LLM client's pooled
    connections belong to the server loop, and awaiting them from another loop hangs forever.
    """
    try:
        await _process_session_async(session_id)
    except Exception:
        # Without this the session sits in "processing" forever and the UI spins
        logger.exception("Batch processing crashed for session %s", session_id)
        with Session(engine) as db:
            session = db.get(ScreeningSession, session_id)
            if session:
                session.status = "failed"
                db.add(session)
                db.commit()


async def _process_session_async(session_id: str):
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

        # Stamp captured once so a mid-batch config change can't produce a mixed audit trail
        scored_model = f"{llm_client.provider}:{llm_client.model}"
        scored_criteria_version = session.criteria_version

        processed = 0
        qualified = 0
        total_input_tokens = session.total_input_tokens or 0
        total_output_tokens = session.total_output_tokens or 0
        total_cache_creation_tokens = session.total_cache_creation_tokens or 0
        total_cache_read_tokens = session.total_cache_read_tokens or 0

        empty_usage = {
            "input_tokens": 0,
            "output_tokens": 0,
            "cache_creation_input_tokens": 0,
            "cache_read_input_tokens": 0,
        }
        semaphore = asyncio.Semaphore(max(1, settings.SCORING_CONCURRENCY))

        async def score_one(candidate_id: str, text: str):
            """Runs concurrently. Only awaits the LLM and returns data: it must
            never touch ORM objects or the DB session."""
            async with semaphore:
                try:
                    result, usage = await score_resume(text, criteria_json)
                    return candidate_id, result, usage
                except Exception as e:
                    logger.error("Failed to score candidate %s: %s", candidate_id, e)
                    return candidate_id, None, empty_usage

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
                    candidate.passed_dealbreakers = result.get("passed_dealbreakers")
                    candidate.rejection_reason = result.get("rejection_reason")
                    candidate.final_score = result.get("final_score")
                    candidate.one_liner = result.get("one_liner")
                    candidate.category_scores_json = json.dumps(result.get("category_scores"))
                    candidate.strengths_json = json.dumps(result.get("strengths"))
                    candidate.concerns_json = json.dumps(result.get("concerns"))
                    candidate.highlights_json = json.dumps(result.get("highlights"))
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
            total_input_tokens += usage.get("input_tokens", 0)
            total_output_tokens += usage.get("output_tokens", 0)
            total_cache_creation_tokens += usage.get("cache_creation_input_tokens", 0)
            total_cache_read_tokens += usage.get("cache_read_input_tokens", 0)

            # Update progress incrementally
            session.processed_count = processed
            session.qualified_count = qualified
            session.total_input_tokens = total_input_tokens
            session.total_output_tokens = total_output_tokens
            session.total_cache_creation_tokens = total_cache_creation_tokens
            session.total_cache_read_tokens = total_cache_read_tokens
            db.add(session)
            db.add(candidate)
            db.commit()  # Commit per result so frontend sees progress

        # Pool insights: one extra call; failure must never fail the batch
        scored = [c for c in candidates if c.processed_at is not None]
        if scored:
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
                insights, usage = await generate_pool_insights(criteria_json, pool)
                if insights.get("summary"):
                    session.insights_json = json.dumps(insights)
                total_input_tokens += usage.get("input_tokens", 0)
                total_output_tokens += usage.get("output_tokens", 0)
                total_cache_creation_tokens += usage.get("cache_creation_input_tokens", 0)
                total_cache_read_tokens += usage.get("cache_read_input_tokens", 0)
                session.total_input_tokens = total_input_tokens
                session.total_output_tokens = total_output_tokens
                session.total_cache_creation_tokens = total_cache_creation_tokens
                session.total_cache_read_tokens = total_cache_read_tokens
            except Exception as e:
                logger.error("Pool insights failed for session %s: %s", session_id, type(e).__name__)

        session.status = "completed"
        db.add(session)
        db.commit()

        # Log with cache savings info
        cache_savings = total_cache_read_tokens
        logger.info(
            "Completed batch processing for session %s. Tokens: %s in, %s out. "
            "Cache: %s created, %s read (saved)",
            session_id,
            total_input_tokens,
            total_output_tokens,
            total_cache_creation_tokens,
            cache_savings,
        )
