"""Typed shapes for LLM output, with the leniency the pipeline has always applied."""

import math
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator


def _str_list(value: object, limit: int | None = None) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(v) for v in value if isinstance(v, (str, int, float)) and str(v).strip()][:limit]


class CriteriaDraft(BaseModel):
    human_readable: str = Field(min_length=1)
    structured: dict[str, Any] = Field(default_factory=dict)
    changes_made: str | None = None

    @field_validator("structured", mode="before")
    @classmethod
    def _null_structured(cls, v: object) -> object:
        return {} if v is None else v


class ScoreResult(BaseModel):
    passed_dealbreakers: bool
    rejection_reason: str | None = None
    final_score: int = Field(ge=0, le=100)
    one_liner: str = ""
    category_scores: dict[str, Any] = Field(default_factory=dict)
    strengths: list[str] = Field(default_factory=list)
    concerns: list[str] = Field(default_factory=list)
    highlights: list[str] = Field(default_factory=list)

    @field_validator("final_score", mode="before")
    @classmethod
    def _not_bool(cls, v: object) -> object:
        # Pydantic would read true as 1; a verdict in the score field is not a score
        if isinstance(v, bool):
            raise ValueError("must be a number from 0 to 100, not true or false")
        return v

    @model_validator(mode="before")
    @classmethod
    def _lenient(cls, data: object) -> object:
        """Usable replies the pipeline always stored: float scores, nulls, odd list items.
        The verdict and the score stay required."""
        if not isinstance(data, dict):
            return data
        out = dict(data)
        score = out.get("final_score")
        if isinstance(score, (int, float)) and not isinstance(score, bool) and math.isfinite(score):
            out["final_score"] = round(score)  # the 0..100 bound still applies after rounding
        if out.get("one_liner") is None:
            out["one_liner"] = ""
        if out.get("category_scores") is None:
            out["category_scores"] = {}
        for key in ("strengths", "concerns", "highlights"):
            out[key] = _str_list(out.get(key))
        return out


class PoolInsights(BaseModel):
    summary: str = ""
    common_gaps: list[str] = Field(default_factory=list, max_length=5)
    standouts: list[str] = Field(default_factory=list, max_length=3)

    @model_validator(mode="before")
    @classmethod
    def _lenient(cls, data: object) -> dict[str, Any]:
        raw = data if isinstance(data, dict) else {}
        summary = raw.get("summary")
        return {
            "summary": summary.strip() if isinstance(summary, str) else "",
            "common_gaps": _str_list(raw.get("common_gaps"), 5),
            "standouts": _str_list(raw.get("standouts"), 3),
        }


class InterviewQuestion(BaseModel):
    question: str = Field(min_length=1)
    why: str = ""

    @field_validator("question", mode="before")
    @classmethod
    def _strip_question(cls, v: object) -> object:
        return v.strip() if isinstance(v, str) else v

    @field_validator("why", mode="before")
    @classmethod
    def _clean_why(cls, v: object) -> str:
        return v.strip() if isinstance(v, str) else ""


class InterviewQuestions(BaseModel):
    questions: list[InterviewQuestion] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _drop_malformed(cls, data: object) -> dict[str, Any]:
        items = data.get("questions") if isinstance(data, dict) else None
        kept: list[dict[str, Any]] = []
        for item in items if isinstance(items, list) else []:
            if isinstance(item, dict) and isinstance(item.get("question"), str) and item["question"].strip():
                kept.append(item)
        return {"questions": kept[:5]}
