import json

from app.prompts.pool_insights import POOL_INSIGHTS_SYSTEM, POOL_INSIGHTS_USER_TEMPLATE
from app.services.llm.client import llm_client


def _str_list(value, limit: int) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v) for v in value if isinstance(v, (str, int, float)) and str(v).strip()][:limit]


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
    raw = raw if isinstance(raw, dict) else {}
    summary = raw.get("summary")
    return {
        "summary": summary.strip() if isinstance(summary, str) else "",
        "common_gaps": _str_list(raw.get("common_gaps"), 5),
        "standouts": _str_list(raw.get("standouts"), 3),
    }, usage
