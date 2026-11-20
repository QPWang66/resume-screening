from pydantic import BaseModel, field_validator
from typing import Optional, Literal

# Model families this app refuses to use (matched as a substring of the model ID)
BLOCKED_MODEL_KEYWORDS = ("fable",)


def is_blocked_model(model: str) -> bool:
    return any(k in model.lower() for k in BLOCKED_MODEL_KEYWORDS)


class LLMConfig(BaseModel):
    provider: Literal["openai", "anthropic"]
    model: str
    base_url: Optional[str] = None
    api_key: Optional[str] = None

    @field_validator("model")
    @classmethod
    def reject_blocked(cls, v: str) -> str:
        if is_blocked_model(v):
            raise ValueError(f"Model '{v}' is blocked in this app")
        return v
