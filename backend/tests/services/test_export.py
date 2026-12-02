import csv
import io

import pytest

from app.db.tables import Candidate
from app.services.export import results_csv


def _row(**fields) -> list[str]:
    c = Candidate(**{"session_id": "s", "filename": "cv.pdf", "original_text": "text", **fields})
    return list(csv.reader(io.StringIO(results_csv([c]))))[1]


@pytest.mark.parametrize("start", ["=", "+", "-", "@", "\t", "\r"])
def test_formula_like_cells_are_made_plain_text(start):
    payload = f'{start}HYPERLINK("http://x","y")'
    row = _row(filename=f"{start}cv.pdf", notes=payload, one_liner=payload, rejection_reason=payload)
    assert row[1] == f"'{start}cv.pdf"
    assert row[5:8] == [f"'{payload}"] * 3


def test_ordinary_cells_are_unchanged():
    row = _row(final_score=80, passed_dealbreakers=True, one_liner="Strong SQL; 5 years", notes="")
    assert row[:8] == ["1", "cv.pdf", "80", "Qualified", "", "", "Strong SQL; 5 years", ""]
