"""The app's LLM tasks: prompt in, validated domain model out. Each takes its provider explicitly."""

import json
from typing import Any

from app.domain.models import CriteriaDraft, InterviewQuestion, InterviewQuestions, PoolInsights, ScoreResult
from app.domain.usage import TokenUsage
from app.llm.prompts.criteria_gen import CRITERIA_GEN_SYSTEM, CRITERIA_GEN_USER_TEMPLATE
from app.llm.prompts.criteria_refine import CRITERIA_REFINE_SYSTEM, CRITERIA_REFINE_USER_TEMPLATE
from app.llm.prompts.interview_questions import INTERVIEW_QUESTIONS_SYSTEM, INTERVIEW_QUESTIONS_USER_TEMPLATE
from app.llm.prompts.pool_insights import POOL_INSIGHTS_SYSTEM, POOL_INSIGHTS_USER_TEMPLATE
from app.llm.prompts.resume_score import RESUME_SCORE_SYSTEM_TEMPLATE, RESUME_SCORE_USER_TEMPLATE
from app.llm.provider import LLMProvider
from app.llm.structured import structured_call


async def draft_criteria(
    p: LLMProvider, job_description: str, notes: str
) -> tuple[CriteriaDraft, TokenUsage]:
    user = CRITERIA_GEN_USER_TEMPLATE.format(jd_text=job_description, notes=notes)
    return await structured_call(p, CRITERIA_GEN_SYSTEM, user, CriteriaDraft)


async def refine_criteria(
    p: LLMProvider,
    current_human: str,
    current_json: dict[str, Any],
    request: str,
    history: list[tuple[str, str]],
) -> tuple[CriteriaDraft, TokenUsage]:
    """`history`: earlier (role, message) turns, oldest first."""
    history_text = ""
    if history:
        history_text = "\n\nPAST CONVERSATION:\n" + "\n".join(
            f"{role.upper()}: {message}" for role, message in history
        )
    user = CRITERIA_REFINE_USER_TEMPLATE.format(
        current_human_readable=current_human,
        current_json=json.dumps(current_json, indent=2),
        hr_message=history_text + "\n\nCURRENT REQUEST: " + request,
    )
    return await structured_call(p, CRITERIA_REFINE_SYSTEM, user, CriteriaDraft)


async def score_resume(
    p: LLMProvider, resume_text: str, criteria: dict[str, Any]
) -> tuple[ScoreResult, TokenUsage]:
    # The criteria live in the system prompt, cached across every resume in a batch
    system = RESUME_SCORE_SYSTEM_TEMPLATE.format(structured_criteria_json=json.dumps(criteria, indent=2))
    user = RESUME_SCORE_USER_TEMPLATE.format(resume_text=resume_text)
    return await structured_call(p, system, user, ScoreResult, cache_system=True)


async def summarise_pool(
    p: LLMProvider, criteria: dict[str, Any], pool: list[dict[str, Any]]
) -> tuple[PoolInsights, TokenUsage]:
    """`pool`: [{score, passed_dealbreakers, one_liner, concerns}] only. Never resume text or filenames."""
    user = POOL_INSIGHTS_USER_TEMPLATE.format(
        criteria_json=json.dumps(criteria, indent=2),
        count=len(pool),
        candidates_json=json.dumps(pool, indent=2),
    )
    return await structured_call(p, POOL_INSIGHTS_SYSTEM, user, PoolInsights)


async def suggest_interview_questions(
    p: LLMProvider,
    criteria: dict[str, Any],
    concerns: list[str],
    category_scores: dict[str, Any] | None,
    claims: list[str],
    resume_text: str,
) -> tuple[list[InterviewQuestion], TokenUsage]:
    """Up to 5 questions; may be empty when the reply held nothing usable."""
    user = INTERVIEW_QUESTIONS_USER_TEMPLATE.format(
        criteria_json=json.dumps(criteria, indent=2),
        concerns_json=json.dumps(concerns or []),
        category_scores_json=json.dumps(category_scores or {}, indent=2),
        claims_json=json.dumps(claims or []),
        resume_text=resume_text or "",
    )
    out, usage = await structured_call(p, INTERVIEW_QUESTIONS_SYSTEM, user, InterviewQuestions)
    return out.questions, usage
