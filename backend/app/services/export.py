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
                c.filename,
                c.final_score if c.final_score is not None else "-",
                status,
                (c.decision or "").capitalize(),
                c.notes or "",
                c.one_liner or "",
                c.rejection_reason or "",
                f"{c.scored_model} · criteria v{c.scored_criteria_version}" if c.scored_model else "",
            ]
        )
        if status != "Skipped":
            rank += 1
    return out.getvalue()
