"""Text from uploaded resumes: PDF (OCR for scanned files, when Tesseract is installed) and Word.

Each function returns `(text, warning)`. Warnings are shown to the reviewer, so they are fixed
messages: a parser's own error text can quote the file. Failures are logged by type only."""

import functools
import io
import logging
import os
import platform

import pypdf

logger = logging.getLogger(__name__)

MIN_CHARS = 50  # less than this is treated as no text (a scanned page yields a few stray characters)

OCR_USED = "Text extracted using OCR (image-based PDF)"
OCR_FAILED = "OCR could not read this PDF (it may be encrypted or corrupted)"
OCR_MISSING = "Image-based PDF detected but OCR is not available. Install Tesseract OCR to process this file."
PDF_NO_TEXT = "Could not extract text from PDF (may be encrypted or corrupted)"
DOCX_UNREADABLE = "Could not read Word document (may be corrupted)"
DOCX_NO_TEXT = "Could not extract text from Word document (it may be empty or image-only)"

# Where the Windows installers put Tesseract and Poppler (pdf2image needs Poppler's binaries)
_WINDOWS_TESSERACT = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    os.path.expanduser(r"~\AppData\Local\Programs\Tesseract-OCR\tesseract.exe"),
]
_WINDOWS_POPPLER = [
    os.path.expanduser(r"~\poppler-24.08.0\Library\bin"),
    os.path.expanduser(r"~\poppler\Library\bin"),
    r"C:\poppler-24.08.0\Library\bin",
    r"C:\poppler\Library\bin",
    r"C:\Program Files\poppler\Library\bin",
    r"C:\Program Files\poppler-24.08.0\Library\bin",
]


@functools.cache
def ocr_tools() -> tuple[bool, str | None]:
    """(available, Poppler path or None). Probed once, on the first scanned PDF rather than at
    import: the probe starts a Tesseract process."""
    try:
        import pdf2image  # noqa: F401
        import pytesseract
    except ImportError:
        logger.warning("OCR packages not installed; scanned PDFs can't be read")
        return False, None
    poppler = None
    if platform.system() == "Windows":
        tesseract = next((p for p in _WINDOWS_TESSERACT if os.path.exists(p)), None)
        if tesseract:
            pytesseract.pytesseract.tesseract_cmd = tesseract
        poppler = next((p for p in _WINDOWS_POPPLER if os.path.exists(p)), None)
    try:
        pytesseract.get_tesseract_version()
    except Exception as e:
        logger.info("Tesseract not available (%s); scanned PDFs can't be read", type(e).__name__)
        return False, None
    return True, poppler


def extract_text_from_pdf(content: bytes) -> tuple[str, str | None]:
    """The text layer if it has enough text; otherwise OCR, when available."""
    text = ""
    try:
        pages = pypdf.PdfReader(io.BytesIO(content)).pages
        text = "\n".join(t for page in pages if (t := page.extract_text())).strip()
    except Exception as e:
        logger.error("PDF text extraction failed: %s", type(e).__name__)
    if len(text) > MIN_CHARS:
        return text, None

    available, poppler = ocr_tools()
    if not available:
        return "", OCR_MISSING
    logger.info("PDF has little or no text layer; trying OCR")
    try:
        import pytesseract
        from pdf2image import convert_from_bytes

        if poppler:
            images = convert_from_bytes(content, dpi=200, poppler_path=poppler)
        else:
            images = convert_from_bytes(content, dpi=200)
        ocr_text = "\n".join(t for image in images if (t := pytesseract.image_to_string(image))).strip()
    except Exception as e:
        logger.error("OCR failed: %s", type(e).__name__)
        return text, OCR_FAILED
    if len(ocr_text) > MIN_CHARS:
        return ocr_text, OCR_USED
    return "", PDF_NO_TEXT


def extract_text_from_docx(content: bytes) -> tuple[str, str | None]:
    """Paragraphs, then table rows (resume templates often lay out skills in tables)."""
    import docx

    try:
        doc = docx.Document(io.BytesIO(content))
    except Exception as e:
        logger.error("DOCX extraction failed: %s", type(e).__name__)
        return "", DOCX_UNREADABLE
    parts = [p.text for p in doc.paragraphs]
    for table in doc.tables:
        for row in table.rows:
            parts.append(" | ".join(cell.text for cell in row.cells))
    text = "\n".join(p for p in parts if p.strip()).strip()
    if len(text) < MIN_CHARS:
        return "", DOCX_NO_TEXT
    return text, None
