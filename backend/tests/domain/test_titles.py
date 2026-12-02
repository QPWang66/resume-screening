from app.domain.titles import session_title


def test_typed_title_wins_and_is_stripped():
    assert session_title("  QA Lead ", "anything") == "QA Lead"


def test_seeking_pattern():
    jd = "Job Summary\nWe are seeking a Data Analyst Intern to join our team."
    assert session_title(None, jd) == "Data Analyst Intern"


def test_first_non_generic_line():
    assert session_title(None, "Job Summary:\nSenior Engineer\nBuild things.") == "Senior Engineer"


def test_blank_title_and_empty_jd():
    assert session_title("   ", "") == "Untitled role"
    assert len(session_title(None, "x" * 200)) == 80
