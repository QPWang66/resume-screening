"""Results as a spreadsheet (CSV). The printable shortlist lives in report.py."""

import csv
import io

from app.db.tables import Candidate

HEADER = [
    "Rank",
    "Filename",
    "Score",
    "Status",
    "Decision",
    "Notes",
    "One Liner",
    "Rejection Reason",
    "Scored By",
]


# A cell starting with one of these is run as a formula by Excel and other spreadsheets (OWASP
# "CSV injection"). Filenames come from applicants and summaries from a model reading their text.
_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _cell(value: str) -> str:
    """Text from outside the app, made inert: a leading apostrophe makes the cell plain text."""
    return f"'{value}" if value.startswith(_FORMULA_START) else value


def _status(c: Candidate) -> str:
    if c.extraction_warning and not c.original_text:
        return "Skipped"
    if c.passed_dealbreakers:
        return "Qualified"
    if c.passed_dealbreakers is False:
        return "Rejected"
    return "Pending"


def results_csv(candidates: list[Candidate]) -> str:
    """One row per candidate, in the order given (pass them ranked). Skipped rows get no rank."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(HEADER)
    rank = 1
    for c in candidates:
        status = _status(c)
        writer.writerow(
            [
                rank if status != "Skipped" else "-",
                _cell(c.filename),
                c.final_score if c.final_score is not None else "-",
                status,
                (c.decision or "").capitalize(),
                _cell(c.notes or ""),
                _cell(c.one_liner or ""),
                _cell(c.rejection_reason or ""),
                _cell(f"{c.scored_model} · criteria v{c.scored_criteria_version}" if c.scored_model else ""),
            ]
        )
        if status != "Skipped":
            rank += 1
    return out.getvalue()
