from app.domain.warnings import SCORING_FAILED_WARNING, with_scoring_failed, without_scoring_failed


def test_with_scoring_failed():
    assert with_scoring_failed(None) == SCORING_FAILED_WARNING
    assert with_scoring_failed("OCR used") == f"OCR used {SCORING_FAILED_WARNING}"
    once = with_scoring_failed("OCR used")
    assert with_scoring_failed(once) == once  # idempotent


def test_without_scoring_failed():
    assert without_scoring_failed(None) is None
    assert without_scoring_failed(SCORING_FAILED_WARNING) is None
    assert without_scoring_failed(f"OCR used {SCORING_FAILED_WARNING}") == "OCR used"
    assert without_scoring_failed("OCR used") == "OCR used"
