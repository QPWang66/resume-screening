"""Scoring a session's resumes: the work one job does. The job worker decides when it runs."""

import asyncio
import contextlib
import logging
from collections.abc import AsyncGenerator
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Engine
from sqlmodel import Session

from app.db.engine import session_scope
from app.db.tables import Candidate, Job, ScreeningSession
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
from app.repositories.candidates import CandidateRepository

logger = logging.getLogger(__name__)

# (candidate id, result or None if scoring failed, usage)
Scored = tuple[str, ScoreResult | None, TokenUsage]


def _already_scored(c: Candidate, criteria_version: int, run_started: datetime | None) -> bool:
    """Scored for the current criteria by this run: at or after `run_started`, when the run was
    requested (`criteria_locked_at`). A score from an earlier run of the same criteria (say, with
    another model) is redone. Both times are naive UTC as read from the database; sessions from
    before the lock was recorded fall back to the version alone."""
    if c.processed_at is None or c.scored_criteria_version != criteria_version:
        return False
    return run_started is None or c.processed_at >= run_started


def _apply(c: Candidate, result: ScoreResult, scored_model: str, criteria_version: int) -> None:
    c.passed_dealbreakers = result.passed_dealbreakers
    c.rejection_reason = result.rejection_reason
    c.final_score = result.final_score
    c.one_liner = result.one_liner
    c.category_scores = result.category_scores
    c.strengths = result.strengths
    c.concerns = result.concerns
    c.highlights = result.highlights
    c.processed_at = datetime.now(UTC)
    c.scored_model = scored_model
    c.scored_criteria_version = criteria_version
    c.extraction_warning = without_scoring_failed(c.extraction_warning)


class ScoringRunner:
    def __init__(self, engine: Engine, llm: LLMRegistry, concurrency: int) -> None:
        self._engine = engine
        self._llm = llm
        self._concurrency = max(1, concurrency)

    async def run(self, job: Job) -> None:
        """Score the job's session: `queued → processing → completed`. A candidate whose scoring
        fails is marked and skipped; anything else that goes wrong propagates to the worker.
        A resumed job keeps the scores the interrupted run itself made for the current criteria."""
        with session_scope(self._engine) as db:
            await self._run(db, job)

    async def _run(self, db: Session, job: Job) -> None:
        session = db.get(ScreeningSession, job.session_id)
        if session is None:
            logger.warning("Session %s was deleted before its job %s ran", job.session_id, job.id)
            return
        if session.status == SessionStatus.QUEUED:
            session.status = transition(session.status, SessionStatus.PROCESSING)
        elif session.status != SessionStatus.PROCESSING:
            # The run already finished (the process stopped before closing the job): nothing to do
            logger.info("Session %s is %s; job %s has nothing to score", session.id, session.status, job.id)
            return

        candidates = CandidateRepository(db).list_for_session(session.id)
        criteria = session.criteria or {}
        criteria_version = session.criteria_version
        blind = bool(session.blind_mode)

        # Provider and stamp captured once so a mid-batch config change can't produce a mixed
        # audit trail. No provider: every candidate is marked failed.
        provider: LLMProvider | None
        try:
            provider = self._llm.provider
        except LLMUnavailable:
            provider = None
        scored_model = self._llm.audit_stamp

        run_started = session.criteria_locked_at
        kept = [c for c in candidates if job.resumed and _already_scored(c, criteria_version, run_started)]
        kept_ids = {c.id for c in kept}
        processed = len(kept)
        qualified = sum(1 for c in kept if c.passed_dealbreakers)
        session.processed_count = processed
        session.qualified_count = qualified
        db.add(session)
        db.commit()

        by_id = {c.id: c for c in candidates}
        texts = [
            (c.id, redact_pii(c.original_text) if blind else c.original_text)
            for c in candidates
            if c.original_text and c.id not in kept_ids
        ]
        logger.info(
            "Scoring session %s: %d resumes, %d kept from an interrupted run",
            session.id,
            len(texts),
            len(kept),
        )

        # All ORM mutation and commits happen here, in a single consumer loop. aclosing: if this
        # loop raises (a failed commit), the scoring calls still running are cancelled right away.
        async with contextlib.aclosing(self._score_all(provider, criteria, texts)) as results:
            async for candidate_id, result, usage in results:
                candidate = by_id[candidate_id]
                if result is not None:
                    _apply(candidate, result, scored_model, criteria_version)
                    processed += 1
                    if result.passed_dealbreakers:
                        qualified += 1
                else:
                    candidate.extraction_warning = with_scoring_failed(candidate.extraction_warning)
                session.add_usage(usage)
                session.processed_count = processed
                session.qualified_count = qualified
                db.add(session)
                db.add(candidate)
                db.commit()  # per result, so the UI sees progress

        await self._add_insights(session, candidates, provider, criteria)
        session.status = transition(session.status, SessionStatus.COMPLETED)
        db.add(session)
        db.commit()

        totals = session.usage
        logger.info(
            "Completed scoring for session %s. Tokens: %s in, %s out. Cache: %s created, %s read (saved)",
            session.id,
            totals.input_tokens,
            totals.output_tokens,
            totals.cache_creation_input_tokens,
            totals.cache_read_input_tokens,
        )

    async def _score_all(
        self, provider: LLMProvider | None, criteria: dict[str, Any], texts: list[tuple[str, str]]
    ) -> AsyncGenerator[Scored, None]:
        """Score the first resume alone so it writes the prompt cache (the shared system prompt),
        then the rest concurrently, at most `concurrency` at a time, yielding in completion order."""
        semaphore = asyncio.Semaphore(self._concurrency)

        async def score_one(candidate_id: str, text: str) -> Scored:
            """Runs concurrently. Only awaits the LLM and returns data: it must never touch ORM
            objects or the DB session."""
            async with semaphore:
                try:
                    if provider is None:
                        raise LLMUnavailable(NO_PROVIDER)
                    result, usage = await score_resume(provider, text, criteria)
                    return candidate_id, result, usage
                except Exception as e:  # LLMBadOutput, LLMUnavailable, or anything unexpected
                    logger.error("Failed to score candidate %s: %s", candidate_id, type(e).__name__)
                    return candidate_id, None, TokenUsage.ZERO

        if not texts:
            return
        yield await score_one(*texts[0])
        rest = [asyncio.create_task(score_one(*t)) for t in texts[1:]]
        try:
            for next_done in asyncio.as_completed(rest):
                yield await next_done
        finally:
            # The job was cancelled (worker stopping) or the consumer failed: stop the calls still
            # running and wait for them, so none outlives the run
            for task in rest:
                task.cancel()
            await asyncio.gather(*rest, return_exceptions=True)

    async def _add_insights(
        self,
        session: ScreeningSession,
        candidates: list[Candidate],
        provider: LLMProvider | None,
        criteria: dict[str, Any],
    ) -> None:
        """One extra call summarising the pool; its failure never fails the run."""
        scored = [c for c in candidates if c.processed_at is not None]
        if not scored or provider is None:
            return
        pool = [
            {
                "score": c.final_score,
                "passed_dealbreakers": c.passed_dealbreakers,
                "one_liner": c.one_liner,
                "concerns": c.concerns or [],
            }
            for c in scored
        ]
        try:
            insights, usage = await summarise_pool(provider, criteria, pool)
        except Exception as e:
            logger.error("Pool insights failed for session %s: %s", session.id, type(e).__name__)
            return
        if insights.summary:
            session.insights = insights.model_dump()
        session.add_usage(usage)
