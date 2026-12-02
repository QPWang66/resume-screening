import pytest
from pydantic import ValidationError

from app.domain.models import CriteriaDraft, InterviewQuestions, PoolInsights, ScoreResult


def test_score_result_rejects_out_of_range():
    with pytest.raises(ValidationError):
        ScoreResult(passed_dealbreakers=True, final_score=101)
    with pytest.raises(ValidationError):
        ScoreResult(passed_dealbreakers=True, final_score=-1)
    assert ScoreResult(passed_dealbreakers=False, final_score=0).strengths == []


def test_criteria_draft_requires_text():
    with pytest.raises(ValidationError):
        CriteriaDraft(human_readable="")
    assert CriteriaDraft(human_readable="x").structured == {}


def test_interview_questions_drop_malformed_and_cap_at_five():
    raw = {
        "questions": [{"question": " Q1 ", "why": 3}, {"nope": 1}]
        + [{"question": f"Q{i}"} for i in range(2, 9)]
    }
    qs = InterviewQuestions.model_validate(raw).questions
    assert [q.question for q in qs] == ["Q1", "Q2", "Q3", "Q4", "Q5"] and qs[0].why == ""


def test_interview_questions_tolerate_garbage():
    assert InterviewQuestions.model_validate({"questions": "x"}).questions == []
    assert InterviewQuestions.model_validate("x").questions == []
    assert InterviewQuestions.model_validate({"questions": [{"question": "  "}, "s"]}).questions == []


def test_interview_why_is_stripped():
    qs = InterviewQuestions.model_validate({"questions": [{"question": "Q", "why": " because "}]}).questions
    assert qs[0].why == "because"


def test_pool_insights_lenient():
    assert PoolInsights.model_validate({"summary": None, "common_gaps": "x"}).common_gaps == []


def test_pool_insights_normalises_and_caps():
    p = PoolInsights.model_validate(
        {
            "summary": " ok ",
            "common_gaps": [*"abcdefg", " ", None, 3],
            "standouts": ["a", 2, "b", "c", "d"],
        }
    )
    assert p.summary == "ok"
    assert p.common_gaps == list("abcde")
    assert p.standouts == ["a", "2", "b"]
    assert PoolInsights.model_validate("junk") == PoolInsights()
