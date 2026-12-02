import json

from app.domain.models import InterviewQuestions
from app.llm.prompts.interview_questions import (
    INTERVIEW_QUESTIONS_SYSTEM,
    INTERVIEW_QUESTIONS_USER_TEMPLATE,
)
from app.services.llm.client import llm_client


async def generate_interview_questions(
    criteria, concerns, category_scores, claims, resume_text
) -> tuple[list[dict], dict]:
    """Returns (up to 5 normalised {question, why} dicts, usage). May return an empty list."""
    user = INTERVIEW_QUESTIONS_USER_TEMPLATE.format(
        criteria_json=json.dumps(criteria, indent=2),
        concerns_json=json.dumps(concerns or []),
        category_scores_json=json.dumps(category_scores or {}, indent=2),
        claims_json=json.dumps(claims or []),
        resume_text=resume_text or "",
    )
    raw, usage = await llm_client.generate_json(system=INTERVIEW_QUESTIONS_SYSTEM, user=user, use_cache=False)
    questions = InterviewQuestions.model_validate(raw).questions
    return [q.model_dump() for q in questions], usage
