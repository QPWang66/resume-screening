"""The only place LLM text becomes data: strip fences, parse JSON, validate against a schema."""

import json
import logging
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.domain.errors import LLMBadOutput
from app.domain.usage import TokenUsage
from app.llm.provider import LLMProvider

logger = logging.getLogger(__name__)

M = TypeVar("M", bound=BaseModel)

BAD_OUTPUT = "The AI returned an unusable answer. Try again."


def _strip_fences(text: str) -> str:
    # JSON mode usually returns raw JSON, but some models wrap it in a markdown fence anyway
    if "```json" in text:
        text = text.split("```json")[1].split("```")[0]
    elif "```" in text:
        text = text.split("```")[1].split("```")[0]
    return text.strip()


def _describe(error: json.JSONDecodeError | ValidationError) -> str:
    """Error type and field paths only: never the values, which can echo resume text."""
    if isinstance(error, ValidationError):
        paths = sorted({".".join(str(p) for p in e["loc"]) for e in error.errors() if e["loc"]})
        if paths:
            return f"ValidationError at {', '.join(paths)}"
    return type(error).__name__


def _parse(raw: str, schema: type[M]) -> M:
    return schema.model_validate(json.loads(_strip_fences(raw)))


def _log_unusable(provider: LLMProvider, error: Exception, raw: str, attempt: int) -> None:
    # Never log the raw output: it can echo resume text (personal data)
    logger.warning(
        "LLM output unusable: %s (provider=%s, model=%s, raw_length=%d, attempt=%d)",
        type(error).__name__,
        provider.name,
        provider.model,
        len(raw),
        attempt,
    )


async def structured_call(
    provider: LLMProvider, system: str, user: str, schema: type[M], *, cache_system: bool = False
) -> tuple[M, TokenUsage]:
    """Ask for JSON matching `schema`. One corrective retry; then `LLMBadOutput`.

    Provider errors (`LLMUnavailable`) propagate unretried: the SDKs already retry transport errors.
    """
    raw, usage = await provider.complete_json(system, user, cache_system=cache_system)
    try:
        return _parse(raw, schema), usage
    except (json.JSONDecodeError, ValidationError) as e:
        _log_unusable(provider, e, raw, attempt=1)
        hint = _describe(e)

    retry = f"{user}\n\nYour previous reply was not valid: {hint}. Reply with the JSON object only."
    raw, retry_usage = await provider.complete_json(system, retry, cache_system=cache_system)
    usage += retry_usage
    try:
        return _parse(raw, schema), usage
    except (json.JSONDecodeError, ValidationError) as e:
        _log_unusable(provider, e, raw, attempt=2)
        # `from None`: a chained ValidationError prints input_value (the parsed reply) in tracebacks
        raise LLMBadOutput(BAD_OUTPUT) from None
