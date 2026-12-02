from types import SimpleNamespace

import pdf2image
import pytesseract
import pytest

from app.services import extraction
from app.services.extraction import (
    DOCX_NO_TEXT,
    DOCX_UNREADABLE,
    OCR_FAILED,
    OCR_MISSING,
    OCR_USED,
    PDF_NO_TEXT,
    extract_text_from_docx,
    extract_text_from_pdf,
)

LONG = "Senior data engineer with eight years of Python, SQL and Airflow pipelines."


def text_pdf(text: str) -> bytes:
    """A one-page PDF whose text layer holds `text`."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref)
    return bytes(out)


@pytest.fixture
def ocr(monkeypatch):
    """OCR reported available; `ocr(pages=[...])` makes each page image OCR to that text,
    `ocr(error=...)` makes the conversion raise."""

    def _set(pages=(), error=None):
        def convert(content, dpi):
            if error:
                raise error
            return [SimpleNamespace(text=p) for p in pages]

        monkeypatch.setattr(extraction, "ocr_tools", lambda: (True, None))
        monkeypatch.setattr(pdf2image, "convert_from_bytes", convert)
        monkeypatch.setattr(pytesseract, "image_to_string", lambda image: image.text)

    return _set


def test_pdf_text_layer_is_used_without_ocr(monkeypatch):
    monkeypatch.setattr(extraction, "ocr_tools", lambda: pytest.fail("OCR probed"))
    assert extract_text_from_pdf(text_pdf(LONG)) == (LONG, None)


def test_scanned_pdf_without_ocr_says_so(monkeypatch):
    monkeypatch.setattr(extraction, "ocr_tools", lambda: (False, None))
    assert extract_text_from_pdf(b"not a pdf") == ("", OCR_MISSING)


def test_scanned_pdf_is_read_by_ocr(ocr):
    ocr(pages=[LONG, "", "page three"])
    assert extract_text_from_pdf(text_pdf("x")) == (f"{LONG}\npage three", OCR_USED)


def test_ocr_with_too_little_text(ocr):
    ocr(pages=["x"])
    assert extract_text_from_pdf(text_pdf("x")) == ("", PDF_NO_TEXT)


def test_ocr_failure_gives_a_fixed_message_not_the_error_text(ocr, caplog):
    ocr(error=RuntimeError("SECRET page 1: Jane Doe"))
    with caplog.at_level("DEBUG"):
        assert extract_text_from_pdf(text_pdf("short")) == ("short", OCR_FAILED)
    assert "SECRET" not in caplog.text and "RuntimeError" in caplog.text


@pytest.mark.parametrize(("version", "expected"), [(lambda: "5.3", (True, None)), (None, (False, None))])
def test_ocr_tools_probe(monkeypatch, version, expected):
    def missing():
        raise pytesseract.TesseractNotFoundError()

    monkeypatch.setattr(extraction.platform, "system", lambda: "Linux")
    monkeypatch.setattr(pytesseract, "get_tesseract_version", version or missing)
    extraction.ocr_tools.cache_clear()
    try:
        assert extraction.ocr_tools() == expected
    finally:
        extraction.ocr_tools.cache_clear()


def test_docx_messages(make_docx):
    assert extract_text_from_docx(b"not a zip") == ("", DOCX_UNREADABLE)
    assert extract_text_from_docx(make_docx("too short")) == ("", DOCX_NO_TEXT)
    assert extract_text_from_docx(make_docx(LONG)) == (LONG, None)
