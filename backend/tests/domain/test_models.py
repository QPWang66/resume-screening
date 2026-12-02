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


# Score replies the pipeline always stored must keep validating (old code took them as-is)
def _score(**fields):
    return ScoreResult.model_validate({"passed_dealbreakers": True, "final_score": 70, **fields})


def test_score_result_rounds_float_scores():
    assert _score(final_score=72.4).final_score == 72
    assert _score(final_score=72.6).final_score == 73
    assert _score(final_score=100.4).final_score == 100
    with pytest.raises(ValidationError):
        _score(final_score=100.6)  # rounds to 101: still out of range


def test_score_result_null_text_and_collections_become_defaults():
    r = _score(one_liner=None, strengths=None, concerns=None, highlights=None, category_scores=None)
    assert r.one_liner == ""
    assert (r.strengths, r.concerns, r.highlights) == ([], [], [])
    assert r.category_scores == {}
    assert _score(rejection_reason=None).rejection_reason is None


def test_score_result_list_items_are_filtered_like_other_lists():
    r = _score(strengths=[{"s": "x"}, "good", 3, 2.5, "  ", None, ["n"]], concerns="not a list")
    assert r.strengths == ["good", "3", "2.5"]
    assert r.concerns == []


def test_score_result_still_requires_verdict_and_score():
    with pytest.raises(ValidationError):
        ScoreResult.model_validate({"final_score": 70})
    with pytest.raises(ValidationError):
        ScoreResult.model_validate({"passed_dealbreakers": True})
    with pytest.raises(ValidationError):
        ScoreResult.model_validate({"passed_dealbreakers": True, "final_score": None})
    with pytest.raises(ValidationError):
        ScoreResult.model_validate(["not", "an", "object"])


def test_criteria_draft_null_structured_becomes_empty():
    assert CriteriaDraft.model_validate({"human_readable": "x", "structured": None}).structured == {}


@pytest.mark.parametrize("score", [float("inf"), float("-inf"), float("nan"), True, False, -0.6])
def test_non_numeric_or_negative_scores_are_validation_errors(score):
    # A ValidationError (not OverflowError) is what triggers the corrective retry
    with pytest.raises(ValidationError):
        _score(final_score=score)
