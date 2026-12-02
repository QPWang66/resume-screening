SCORING_FAILED_WARNING = "AI scoring failed. Re-run screening to retry."


def with_scoring_failed(existing: str | None) -> str:
    """Keep a real extraction warning (OCR etc.) and add the scoring failure after it."""
    if existing and SCORING_FAILED_WARNING not in existing:
        return f"{existing} {SCORING_FAILED_WARNING}"
    return existing or SCORING_FAILED_WARNING


def without_scoring_failed(existing: str | None) -> str | None:
    """Remove only the scoring-failure warning; other extraction warnings stay."""
    if existing and SCORING_FAILED_WARNING in existing:
        return existing.replace(SCORING_FAILED_WARNING, "").strip() or None
    return existing
