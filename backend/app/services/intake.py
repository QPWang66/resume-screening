"""Getting resumes into a session: uploaded files, or applicants from past sessions."""

import logging
import os
import shutil
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlmodel import Session

from app.db.tables import Candidate
from app.domain.dedupe import text_fingerprint
from app.domain.state import ensure_idle
from app.domain.warnings import without_scoring_failed
from app.repositories.candidates import CandidateRepository
from app.repositories.sessions import SessionRepository
from app.services.extraction import extract_text_from_docx, extract_text_from_pdf
from app.services.schemas import FileError, FileWarning, ImportReport, UploadReport

logger = logging.getLogger(__name__)

ACCEPTED = (".pdf", ".docx")
UNREADABLE = "Could not read this file"


@dataclass(frozen=True)
class IncomingFile:
    """An uploaded file as sent. Callers read at most the size cap + 1 byte, so oversize shows."""

    filename: str
    content: bytes


class IntakeService:
    def __init__(self, db: Session, upload_dir: Path, max_upload_mb: int) -> None:
        self.db = db
        self.upload_dir = upload_dir
        self.max_upload_mb = max_upload_mb
        self.sessions = SessionRepository(db)
        self.candidates = CandidateRepository(db)

    def upload(self, session_id: str, files: Iterable[IncomingFile]) -> UploadReport:
        """Store each acceptable file as a candidate; a bad file is reported, not fatal.

        `files` is consumed one at a time, only after the session checks pass: pass a generator
        so at most one file's bytes are held at once and a refused request reads nothing."""
        session = self.sessions.get(session_id)
        ensure_idle(session.status, "add resumes")
        target = self.upload_dir / session_id
        target.mkdir(parents=True, exist_ok=True)
        max_bytes = self.max_upload_mb * 1024 * 1024

        uploaded = 0
        failed: list[FileError] = []
        warnings: list[FileWarning] = []
        # text hash -> id of the first candidate with it (earlier uploads + this request)
        seen = self.candidates.text_hashes(session_id)
        for file in files:
            # Strip any directory parts so "../../x" can't escape the upload dir
            filename = os.path.basename(file.filename)
            try:
                ext = os.path.splitext(filename)[1].lower()
                if ext not in ACCEPTED:
                    raise ValueError("Only PDF and Word (.docx) files are accepted")
                content = file.content
                if len(content) > max_bytes:
                    raise ValueError(f"File exceeds {self.max_upload_mb} MB")
                if ext == ".pdf" and not content.startswith(b"%PDF"):
                    raise ValueError("Not a valid PDF")
                if ext == ".docx" and not content.startswith(b"PK"):
                    raise ValueError("Not a valid Word document")

                text, warning = (
                    extract_text_from_pdf(content) if ext == ".pdf" else extract_text_from_docx(content)
                )
                text_hash = text_fingerprint(text)
                candidate = Candidate(
                    session_id=session_id,
                    filename=filename,
                    original_text=text,
                    text_hash=text_hash,
                    duplicate_of=seen.get(text_hash) if text_hash else None,
                    extraction_warning=warning,
                    parsed_at=datetime.now(UTC),
                )
                stored = f"{candidate.id}{ext}"
                candidate.stored_filename = stored
                (target / stored).write_bytes(content)
                if text_hash:
                    seen.setdefault(text_hash, candidate.id)
                if warning:
                    warnings.append(FileWarning(filename=filename, warning=warning))
                self.db.add(candidate)
                uploaded += 1
            except ValueError as e:  # our own checks above: written for the reviewer
                failed.append(FileError(filename=filename or file.filename, error=str(e)))
            except Exception as e:
                # A parser's message can quote the file's content: log and show only the kind
                logger.warning("Could not read an uploaded file: %s", type(e).__name__)
                failed.append(FileError(filename=filename or file.filename, error=UNREADABLE))

        session.total_resumes += uploaded
        self.sessions.add(session)
        self.db.commit()
        return UploadReport(uploaded_count=uploaded, failed_files=failed, warnings=warnings)

    def import_past(self, session_id: str) -> ImportReport:
        """Copy applicants (text + file) from other sessions into this one, skipping duplicate text."""
        session = self.sessions.get(session_id)
        ensure_idle(session.status, "add resumes")
        target = self.upload_dir / session_id
        seen = set(self.candidates.text_hashes(session_id))

        imported = skipped = 0
        for src in self.candidates.importable(session_id):
            if not (src.original_text or "").strip():
                continue
            text_hash = text_fingerprint(src.original_text)  # legacy rows have no stored hash
            if not text_hash:
                continue
            if text_hash in seen:
                skipped += 1
                continue
            seen.add(text_hash)

            new = Candidate(
                session_id=session_id,
                filename=src.filename,
                original_text=src.original_text,
                # a source's failed score says nothing about this session
                extraction_warning=without_scoring_failed(src.extraction_warning),
                text_hash=text_hash,
                imported_from_session=src.session_id,
                parsed_at=datetime.now(UTC),
            )
            src_path = self.upload_dir / src.session_id / (src.stored_filename or src.filename)
            if src_path.is_file():
                ext = os.path.splitext(src.filename)[1].lower()
                target.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copyfile(src_path, target / f"{new.id}{ext}")
                    new.stored_filename = f"{new.id}{ext}"
                except OSError:
                    logger.warning("Could not copy resume file for imported candidate %s", new.id)
            self.db.add(new)
            imported += 1

        session.total_resumes += imported
        self.sessions.add(session)
        self.db.commit()
        return ImportReport(imported=imported, skipped_duplicates=skipped)
