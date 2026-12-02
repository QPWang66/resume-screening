import hashlib


def text_fingerprint(text: str | None) -> str | None:
    """sha256 of the lowercased text with all whitespace removed; None for empty text."""
    squashed = "".join((text or "").lower().split())
    return hashlib.sha256(squashed.encode("utf-8")).hexdigest() if squashed else None
