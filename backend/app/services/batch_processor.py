import asyncio
import logging
from collections.abc import AsyncIterator, Coroutine
from datetime import UTC, datetime
from typing import Any

from sqlmodel import Session, select

from app.config import settings
from app.db.engine import engine
from app.db.tables import Candidate, ScreeningSession
from app.domain.enums import SessionStatus
from app.domain.errors import LLMUnavailable
from app.domain.models import ScoreResult
from app.domain.redact import redact_pii
from app.domain.state import transition
from app.domain.usage import TokenUsage
from app.domain.warnings import with_scoring_failed, without_scoring_failed
from app.llm.provider import LLMProvider
from app.llm.registry import NO_PROVIDER, LLMRegistry
from app.llm.tasks import score_resume, summarise_pool
from app.repositories.jobs import JobRepository

logger = logging.getLogger(__name__)


Scored = tuple[str, ScoreResult | None, TokenUsage]


def mark_scoring_failed(candidate: Candidate) -> None:
    candidate.extraction_warning = with_scoring_failed(candidate.extraction_warning)


def clear_scoring_failed(candidate: Candidate) -> None:
    candidate.extraction_warning = without_scoring_failed(candidate.extraction_warning)


def _finish_jobs(db: Session, session_id: str, error: str | None = None) -> None:
    """Close the session's queued job rows: this processor runs the work itself, it never claims them."""
    jobs = JobRepository(db)
    while (job := jobs.active_for_session(session_id)) is not None:
        if error is None:
            jobs.mark_done(job.id)
        else:
            jobs.mark_failed(job.id, error)


async def process_session_background(session_id: str, llm: LLMRegistry) -> None:
    """
    Runs on the server's own event loop (FastAPI awaits async background tasks there).
    Don't move this to a thread with asyncio.run: the async LLM client's pooled
    connections belong to the server loop, and awaiting them from another loop hangs forever.
    """
    try:
        await _process_session_async(session_id, llm)
    except Exception as e:
        # Without this the session sits in "processing" forever and the UI spins
        logger.exception("Batch processing crashed for session %s", session_id)
        with Session(engine) as db:
            session = db.get(ScreeningSession, session_id)
            if session:
                session.status = SessionStatus.FAILED
                db.add(session)
            _finish_jobs(db, session_id, type(e).__name__)
            db.commit()


async def _process_session_async(session_id: str, llm: LLMRegistry) -> None:
    """
    Background task to process all resumes in a session.
    Tracks token usage across all LLM calls.
    """
    logger.info("Starting batch processing for session %s", session_id)

    with Session(engine) as db:
        session = db.get(ScreeningSession, session_id)
        if not session:
            return
        if session.status == SessionStatus.QUEUED:
            session.status = transition(session.status, SessionStatus.PROCESSING)
            db.add(session)
            db.commit()

        candidates = db.exec(select(Candidate).where(Candidate.session_id == session_id)).all()
        criteria = session.criteria or {}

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
        semaphore = asyncio.Semaphore(max(1, settings.SCORING_CONCURRENCY))

        async def score_one(candidate_id: str, text: str) -> Scored:
            """Runs concurrently. Only awaits the LLM and returns data: it must
            never touch ORM objects or the DB session."""
            async with semaphore:
                try:
                    if provider is None:
                        raise LLMUnavailable(NO_PROVIDER)
                    result, usage = await score_resume(provider, text, criteria)
                    return candidate_id, result, usage
                except Exception as e:
                    logger.error("Failed to score candidate %s: %s", candidate_id, type(e).__name__)
                    return candidate_id, None, TokenUsage.ZERO

        by_id = {c.id: c for c in candidates}
        blind = bool(session.blind_mode)
        tasks: list[Coroutine[Any, Any, Scored]] = [
            score_one(c.id, redact_pii(c.original_text) if blind else c.original_text)
            for c in candidates
            if c.original_text
        ]

        async def results() -> AsyncIterator[Scored]:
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
                    candidate.category_scores = result.category_scores
                    candidate.strengths = result.strengths
                    candidate.concerns = result.concerns
                    candidate.highlights = result.highlights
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
            session.add_usage(usage)

            # Update progress incrementally
            session.processed_count = processed
            session.qualified_count = qualified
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
                        "concerns": c.concerns or [],
                    }
                    for c in scored
                ]
                insights, usage = await summarise_pool(provider, criteria, pool)
                if insights.summary:
                    session.insights = insights.model_dump()
                session.add_usage(usage)
            except Exception as e:
                logger.error("Pool insights failed for session %s: %s", session_id, type(e).__name__)

        session.status = SessionStatus.COMPLETED
        db.add(session)
        _finish_jobs(db, session_id)
        db.commit()

        # Log with cache savings info
        totals = session.usage
        logger.info(
            "Completed batch processing for session %s. Tokens: %s in, %s out. "
            "Cache: %s created, %s read (saved)",
            session_id,
            totals.input_tokens,
            totals.output_tokens,
            totals.cache_creation_input_tokens,
            totals.cache_read_input_tokens,
        )
