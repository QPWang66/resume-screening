import hashlib
from typing import Optional


def text_fingerprint(text: Optional[str]) -> Optional[str]:
    """sha256 of the lowercased text with all whitespace removed; None for empty text."""
    squashed = "".join((text or "").lower().split())
    return hashlib.sha256(squashed.encode("utf-8")).hexdigest() if squashed else None
