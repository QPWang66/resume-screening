import json

from app.domain.models import PoolInsights
from app.llm.prompts.pool_insights import POOL_INSIGHTS_SYSTEM, POOL_INSIGHTS_USER_TEMPLATE
from app.services.llm.client import llm_client


async def generate_pool_insights(criteria_json: dict, candidates: list[dict]) -> tuple[dict, dict]:
    """
    One LLM call per batch summarising the scored pool.

    candidates: [{score, passed_dealbreakers, one_liner, concerns}] only. Never pass resume
    text or filenames. Returns ({summary, common_gaps, standouts}, usage_dict).
    """
    user_prompt = POOL_INSIGHTS_USER_TEMPLATE.format(
        criteria_json=json.dumps(criteria_json, indent=2),
        count=len(candidates),
        candidates_json=json.dumps(candidates, indent=2),
    )
    raw, usage = await llm_client.generate_json(
        system=POOL_INSIGHTS_SYSTEM, user=user_prompt, use_cache=False
    )
    return PoolInsights.model_validate(raw).model_dump(), usage
