import asyncio
import logging

import pytest

from app.domain.errors import LLMBadOutput, LLMUnavailable
from app.domain.models import InterviewQuestions, PoolInsights, ScoreResult
from app.domain.usage import TokenUsage
from app.llm.structured import structured_call

VALID_SCORE = '{"passed_dealbreakers": true, "final_score": 72, "one_liner": "ok"}'


def _run(coro):
    return asyncio.run(coro)


def test_structured_call_strips_fences(fake_provider):
    fake = fake_provider(['```json\n{"summary":"ok"}\n```'])
    out, usage = _run(structured_call(fake, "s", "u", PoolInsights))
    assert out.summary == "ok"
    assert usage == TokenUsage(10, 5)
    assert len(fake.calls) == 1


def test_structured_call_strips_bare_fences(fake_provider):
    fake = fake_provider(['Here it is:\n```\n{"summary":"bare"}\n```\nThanks'])
    out, _ = _run(structured_call(fake, "s", "u", PoolInsights))
    assert out.summary == "bare"


def test_structured_call_retries_once_then_raises(fake_provider):
    fake = fake_provider(["not json", '{"passed_dealbreakers": true}'])  # second lacks final_score
    with pytest.raises(LLMBadOutput) as exc:
        _run(structured_call(fake, "s", "u", ScoreResult))
    assert exc.value.message == "The AI returned an unusable answer. Try again."
    assert len(fake.calls) == 2 and "not valid" in fake.calls[1]["user"]
    assert fake.calls[1]["system"] == "s"
    assert fake.calls[1]["user"].startswith("u\n\nYour previous reply was not valid: JSONDecodeError")
    assert fake.calls[1]["user"].endswith("Reply with the JSON object only.")


def test_structured_call_recovers_on_retry(fake_provider):
    fake = fake_provider(["oops", VALID_SCORE])
    out, usage = _run(structured_call(fake, "s", "u", ScoreResult))
    assert isinstance(out, ScoreResult) and out.final_score == 72 and out.passed_dealbreakers is True
    assert usage == TokenUsage(20, 10)


def test_retry_hint_names_fields_but_never_echoes_values(fake_provider):
    fake = fake_provider(['{"passed_dealbreakers": "SECRET-VALUE", "final_score": 500}', VALID_SCORE])
    _run(structured_call(fake, "s", "u", ScoreResult))
    hint = fake.calls[1]["user"]
    assert "ValidationError" in hint and "passed_dealbreakers" in hint and "final_score" in hint
    assert "SECRET-VALUE" not in hint and "500" not in hint


def test_cache_flag_is_passed_on_both_attempts(fake_provider):
    fake = fake_provider(["oops", VALID_SCORE])
    _run(structured_call(fake, "s", "u", ScoreResult, cache_system=True))
    assert [c["cache_system"] for c in fake.calls] == [True, True]


def test_lenient_models_do_not_retry_on_junk(fake_provider):
    # Old normalisation: malformed items are dropped, not treated as a failed call
    fake = fake_provider(['{"questions": ["bare string", {"question": "  "}]}'])
    out, _ = _run(structured_call(fake, "s", "u", InterviewQuestions))
    assert out.questions == [] and len(fake.calls) == 1

    fake = fake_provider(['["not", "an", "object"]'])
    out, _ = _run(structured_call(fake, "s", "u", PoolInsights))
    assert out.summary == "" and len(fake.calls) == 1


def test_parse_failure_does_not_log_raw_output(fake_provider, caplog):
    # Raw model output can echo resume text (personal data): log only type, provider, model, length
    raw = "Here you go: SECRET-RESUME-TEXT, not json {"
    fake = fake_provider([raw, raw], name="openai", model="test-model")
    caplog.set_level(logging.DEBUG)
    with pytest.raises(LLMBadOutput):
        _run(structured_call(fake, "s", "SECRET-RESUME-TEXT", ScoreResult))
    assert "SECRET-RESUME-TEXT" not in caplog.text
    assert "openai" in caplog.text and "test-model" in caplog.text
    assert "JSONDecodeError" in caplog.text and f"raw_length={len(raw)}" in caplog.text


def test_provider_errors_are_not_retried(fake_provider):
    def down(system, user):
        raise LLMUnavailable("down")

    fake = fake_provider(down)
    with pytest.raises(LLMUnavailable):
        _run(structured_call(fake, "s", "u", ScoreResult))
    assert len(fake.calls) == 1
