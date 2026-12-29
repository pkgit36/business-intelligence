"""Tenant-scoped upload, processing, retry, and persistence orchestration."""

from __future__ import annotations

import hashlib
import logging
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO, Callable
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import sessionmaker

from app.config import Settings
from app.db.models import Document, Invoice, InvoiceLineItem, InvoiceTaxDetail, ProcessingAttempt, Tenant
from app.invoice_schema import InvoiceExtraction
from app.pdf_reader import PDFExtractionError, extract_pdf_bytes, extract_pdf_text
from app.repositories.documents import find_by_hash, get_document, list_document_ids, next_attempt_number
from app.repositories.tenants import get_tenant
from app.services.invoice_persistence import persist_extraction
from app.storage.interface import DocumentStorage

logger = logging.getLogger(__name__)


class DocumentServiceError(ValueError):
    """A safe, user-facing ingestion error."""


def _safe_filename(filename: str) -> str:
    if not isinstance(filename, str):
        raise DocumentServiceError("A PDF filename is required")
    value = Path(filename.replace("\\", "/")).name
    value = "".join(char for char in value if char.isprintable() and char not in "\r\n\x00")
    value = value.strip()[:255]
    if not value:
        value = "upload.pdf"
    if Path(value).suffix.lower() != ".pdf":
        raise DocumentServiceError("Only files with a .pdf filename are accepted")
    return value


def _read_bounded_upload(content: bytes | BinaryIO, max_bytes: int) -> bytes:
    if isinstance(content, bytes):
        if len(content) > max_bytes:
            raise DocumentServiceError("PDF exceeds the configured upload size limit")
        return content
    if not hasattr(content, "read"):
        raise DocumentServiceError("PDF upload must be bytes or a binary stream")
    chunks: list[bytes] = []
    total = 0
    while total <= max_bytes:
        chunk = content.read(min(64 * 1024, max_bytes + 1 - total))
        if not isinstance(chunk, bytes):
            raise DocumentServiceError("PDF upload stream must return bytes")
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    if total > max_bytes:
        raise DocumentServiceError("PDF exceeds the configured upload size limit")
    return b"".join(chunks)


class DocumentService:
    def __init__(
        self,
        session_factory: sessionmaker,
        storage: DocumentStorage,
        settings: Settings | None = None,
        processor: Callable | None = None,
    ):
        self.session_factory = session_factory
        self.storage = storage
        self.settings = settings or Settings()
        if processor is None:
            from app.ai_main import process_invoice
            processor = process_invoice
        self.processor = processor

    def upload_and_process(
        self,
        tenant_id: UUID,
        filename: str,
        content: bytes | BinaryIO,
        *,
        allow_duplicate: bool = False,
    ) -> dict:
        content = _read_bounded_upload(content, self.settings.max_upload_bytes)
        if not content:
            raise DocumentServiceError("PDF upload is empty or invalid")
        safe_name = _safe_filename(filename)
        if not content.startswith(b"%PDF-"):
            raise DocumentServiceError("Upload does not have a PDF signature")
        digest = hashlib.sha256(content).hexdigest()

        # Validate structure before registering or saving corrupt content.
        try:
            pdf_metadata = extract_pdf_bytes(content, safe_name)
        except PDFExtractionError as exc:
            raise DocumentServiceError("Upload is not a readable PDF") from exc

        storage_key = None
        document_id = None
        try:
            with self.session_factory() as session:
                with session.begin():
                    tenant = session.scalar(select(Tenant).where(Tenant.id == tenant_id).with_for_update())
                    if tenant is None:
                        raise DocumentServiceError("Tenant was not found")
                    if not allow_duplicate:
                        existing = find_by_hash(session, tenant_id, digest)
                        if existing is not None:
                            return {"document_id": str(existing.id), "status": existing.status, "duplicate": True}
                    document_id = uuid4()
                    storage_key = self.storage.save(tenant_id, document_id, content)
                    document = Document(
                        id=document_id,
                        tenant_id=tenant_id,
                        original_filename=safe_name,
                        storage_key=storage_key,
                        content_type="application/pdf",
                        file_size_bytes=len(content),
                        sha256=digest,
                        status="processing",
                    )
                    attempt = ProcessingAttempt(
                        tenant_id=tenant_id,
                        document_id=document_id,
                        attempt_number=1,
                        status="running",
                        provider="gemini",
                    )
                    session.add_all([document, attempt])
        except Exception:
            if storage_key is not None and document_id is not None:
                try:
                    self.storage.delete(tenant_id, document_id)
                except Exception as cleanup_error:
                    logger.error(
                        "Upload registration failed and orphan cleanup also failed",
                        extra={"storage_key": storage_key, "cleanup_error_type": type(cleanup_error).__name__},
                    )
            raise

        started = time.monotonic()
        try:
            if pdf_metadata["status"] == "no_extractable_text":
                raise DocumentServiceError("PDF has no selectable text and needs OCR")
            with tempfile.TemporaryDirectory(prefix="bi-invoice-") as temp_dir:
                temporary_pdf = Path(temp_dir) / "source.pdf"
                temporary_pdf.write_bytes(content)
                result = self.processor(temporary_pdf, settings=self.settings)
            extraction = InvoiceExtraction.model_validate(result["invoice"])
            status = result["processing_status"]
            if status not in {"completed", "needs_review"}:
                raise DocumentServiceError("Processor returned an unsupported status")
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            needs_ocr = pdf_metadata is not None and pdf_metadata["status"] == "no_extractable_text"
            error_code = "needs_ocr" if needs_ocr else exc.__class__.__name__[:100]
            with self.session_factory() as session:
                with session.begin():
                    document = get_document(session, tenant_id, document_id)
                    attempt = session.scalar(select(ProcessingAttempt).where(
                        ProcessingAttempt.tenant_id == tenant_id,
                        ProcessingAttempt.document_id == document_id,
                        ProcessingAttempt.attempt_number == 1,
                    ))
                    if document is not None:
                        document.status = "needs_review" if needs_ocr else "failed"
                        document.page_count = pdf_metadata["page_count"] if pdf_metadata else None
                        document.pages_with_text = pdf_metadata["pages_with_text"] if pdf_metadata else None
                        document.last_error_code = error_code
                        document.last_error_message = f"Invoice processing failed ({error_code})."
                    if attempt is not None:
                        attempt.status = "needs_review" if needs_ocr else "failed"
                        attempt.completed_at = datetime.now(timezone.utc)
                        attempt.duration_ms = elapsed_ms
                        attempt.error_code = error_code
                        attempt.error_message = f"Invoice processing failed ({error_code})."
            return {"document_id": str(document_id), "status": "needs_review" if needs_ocr else "failed", "error_code": error_code}

        elapsed_ms = int((time.monotonic() - started) * 1000)
        try:
            with self.session_factory() as session:
                with session.begin():
                    document = get_document(session, tenant_id, document_id)
                    attempt = session.scalar(select(ProcessingAttempt).where(
                        ProcessingAttempt.tenant_id == tenant_id,
                        ProcessingAttempt.document_id == document_id,
                        ProcessingAttempt.attempt_number == 1,
                    ))
                    if document is None or attempt is None:
                        raise RuntimeError("Persisted processing context was not found")
                    document.status = "extracted" if status == "completed" else "needs_review"
                    document.document_type = extraction.document_type.value
                    document.page_count = pdf_metadata["page_count"] if pdf_metadata else result.get("pdf_page_count")
                    document.pages_with_text = pdf_metadata["pages_with_text"] if pdf_metadata else None
                    document.last_error_code = None
                    document.last_error_message = None
                    attempt.status = status
                    attempt.provider = "gemini"
                    attempt.model_name = result.get("model_name")
                    attempt.pages_sent = result.get("pages_sent_to_model")
                    attempt.completed_at = datetime.now(timezone.utc)
                    attempt.duration_ms = elapsed_ms
                    findings = result.get("validation_findings", [])
                    invoice, persisted_findings = persist_extraction(
                        tenant_id, document_id, attempt.id, extraction, findings
                    )
                    session.add_all([invoice, *persisted_findings])
                    session.flush()
        except Exception as exc:
            code = exc.__class__.__name__[:100]
            with self.session_factory() as session:
                with session.begin():
                    document = get_document(session, tenant_id, document_id)
                    attempt = session.scalar(select(ProcessingAttempt).where(
                        ProcessingAttempt.tenant_id == tenant_id,
                        ProcessingAttempt.document_id == document_id,
                        ProcessingAttempt.attempt_number == 1,
                    ))
                    if document is not None:
                        document.status = "failed"
                        document.last_error_code = code
                        document.last_error_message = f"Invoice persistence failed ({code})."
                    if attempt is not None:
                        attempt.status = "failed"
                        attempt.completed_at = datetime.now(timezone.utc)
                        attempt.duration_ms = elapsed_ms
                        attempt.error_code = code
                        attempt.error_message = f"Invoice persistence failed ({code})."
            return {"document_id": str(document_id), "status": "failed", "error_code": code}

        return {
            "document_id": str(document_id),
            "status": "extracted" if status == "completed" else "needs_review",
            "invoice_id": str(invoice.id),
            "duplicate": False,
        }

    def retry(self, tenant_id: UUID, document_id: UUID, *, recover_interrupted: bool = False) -> dict:
        started = time.monotonic()
        pdf_metadata = None
        with self.session_factory() as session:
            with session.begin():
                document = session.scalar(
                    select(Document)
                    .where(Document.tenant_id == tenant_id, Document.id == document_id)
                    .with_for_update()
                )
                if document is None:
                    raise DocumentServiceError("Document was not found for this tenant")
                if document.status == "processing":
                    if not recover_interrupted:
                        raise DocumentServiceError(
                            "Document is already processing; confirm the previous process stopped before recovery"
                        )
                    running_attempt = session.scalar(
                        select(ProcessingAttempt)
                        .where(
                            ProcessingAttempt.tenant_id == tenant_id,
                            ProcessingAttempt.document_id == document_id,
                            ProcessingAttempt.status == "running",
                        )
                        .order_by(ProcessingAttempt.attempt_number.desc())
                        .with_for_update()
                    )
                    if running_attempt is not None:
                        running_attempt.status = "failed"
                        running_attempt.error_code = "interrupted_process"
                        running_attempt.error_message = "Processing was manually recovered after confirming the prior process stopped."
                        running_attempt.completed_at = datetime.now(timezone.utc)
                        running_attempt.duration_ms = int(
                            (running_attempt.completed_at - running_attempt.started_at).total_seconds() * 1000
                        )
                number = next_attempt_number(session, tenant_id, document_id)
                document.status = "processing"
                attempt = ProcessingAttempt(
                    tenant_id=tenant_id,
                    document_id=document_id,
                    attempt_number=number,
                    status="running",
                    provider="gemini",
                )
                session.add(attempt)

        try:
            with self.storage.open(tenant_id, document_id) as handle:
                content = handle.read(self.settings.max_upload_bytes + 1)
            if len(content) > self.settings.max_upload_bytes:
                raise DocumentServiceError("Stored document exceeds the configured upload size limit")
            with tempfile.TemporaryDirectory(prefix="bi-invoice-") as temp_dir:
                temporary_pdf = Path(temp_dir) / "source.pdf"
                temporary_pdf.write_bytes(content)
                pdf_metadata = extract_pdf_text(temporary_pdf)
                if pdf_metadata["status"] == "no_extractable_text":
                    raise DocumentServiceError("PDF has no selectable text and needs OCR")
                result = self.processor(temporary_pdf, settings=self.settings)
            extraction = InvoiceExtraction.model_validate(result["invoice"])
            status = result["processing_status"]
            if status not in {"completed", "needs_review"}:
                raise DocumentServiceError("Processor returned an unsupported status")
        except Exception as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            needs_ocr = pdf_metadata is not None and pdf_metadata["status"] == "no_extractable_text"
            code = (
                "needs_ocr" if needs_ocr
                else "source_file_missing" if isinstance(exc, FileNotFoundError)
                else exc.__class__.__name__[:100]
            )
            with self.session_factory() as session:
                with session.begin():
                    document = get_document(session, tenant_id, document_id)
                    attempt = session.scalar(select(ProcessingAttempt).where(
                        ProcessingAttempt.tenant_id == tenant_id,
                        ProcessingAttempt.document_id == document_id,
                        ProcessingAttempt.attempt_number == number,
                    ))
                    document.status = "needs_review" if needs_ocr else "failed"
                    document.page_count = pdf_metadata["page_count"] if pdf_metadata else None
                    document.pages_with_text = pdf_metadata["pages_with_text"] if pdf_metadata else None
                    document.last_error_code = code
                    document.last_error_message = f"Invoice processing failed ({code})."
                    attempt.status = "needs_review" if needs_ocr else "failed"
                    attempt.completed_at = datetime.now(timezone.utc)
                    attempt.duration_ms = elapsed_ms
                    attempt.error_code = code
                    attempt.error_message = f"Invoice processing failed ({code})."
            return {"document_id": str(document_id), "status": "needs_review" if needs_ocr else "failed", "error_code": code, "attempt_number": number}

        elapsed_ms = int((time.monotonic() - started) * 1000)
        try:
            with self.session_factory() as session:
                with session.begin():
                    document = get_document(session, tenant_id, document_id)
                    attempt = session.scalar(select(ProcessingAttempt).where(
                        ProcessingAttempt.tenant_id == tenant_id,
                        ProcessingAttempt.document_id == document_id,
                        ProcessingAttempt.attempt_number == number,
                    ))
                    if document is None or attempt is None:
                        raise DocumentServiceError("Document was not found for this tenant")
                    invoice, persisted_findings = persist_extraction(
                        tenant_id, document_id, attempt.id, extraction, result.get("validation_findings", [])
                    )
                    existing_invoice = session.scalar(select(Invoice).where(
                        Invoice.tenant_id == tenant_id,
                        Invoice.document_id == document_id,
                    ))
                    if existing_invoice is None:
                        session.add(invoice)
                    else:
                        # Update the current canonical record while preserving prior attempts/findings.
                        for column in Invoice.__table__.columns.keys():
                            if column not in {"id", "tenant_id", "document_id", "created_at", "updated_at"}:
                                setattr(existing_invoice, column, getattr(invoice, column))
                        session.execute(delete(InvoiceLineItem).where(
                            InvoiceLineItem.tenant_id == tenant_id,
                            InvoiceLineItem.invoice_id == existing_invoice.id,
                        ))
                        session.execute(delete(InvoiceTaxDetail).where(
                            InvoiceTaxDetail.tenant_id == tenant_id,
                            InvoiceTaxDetail.invoice_id == existing_invoice.id,
                        ))
                        session.add_all([
                            InvoiceLineItem(
                                tenant_id=tenant_id,
                                invoice_id=existing_invoice.id,
                                line_number=item.line_number,
                                description=item.description,
                                quantity=item.quantity,
                                unit_price=item.unit_price,
                                line_total=item.line_total,
                            )
                            for item in invoice.items
                        ])
                        session.add_all([
                            InvoiceTaxDetail(
                                tenant_id=tenant_id,
                                invoice_id=existing_invoice.id,
                                line_number=tax.line_number,
                                tax_type=tax.tax_type,
                                rate=tax.rate,
                                amount=tax.amount,
                            )
                            for tax in invoice.taxes
                        ])
                    session.add_all(persisted_findings)
                    attempt.status = status
                    attempt.model_name = result.get("model_name")
                    attempt.pages_sent = result.get("pages_sent_to_model")
                    attempt.completed_at = datetime.now(timezone.utc)
                    attempt.duration_ms = elapsed_ms
                    document.status = "extracted" if status == "completed" else "needs_review"
                    document.document_type = extraction.document_type.value
                    document.page_count = pdf_metadata["page_count"] if pdf_metadata else result.get("pdf_page_count")
                    document.pages_with_text = pdf_metadata["pages_with_text"] if pdf_metadata else None
                    document.last_error_code = None
                    document.last_error_message = None
                    session.flush()
                    current_invoice_id = existing_invoice.id if existing_invoice is not None else invoice.id
        except Exception as exc:
            code = exc.__class__.__name__[:100]
            with self.session_factory() as session:
                with session.begin():
                    document = get_document(session, tenant_id, document_id)
                    attempt = session.scalar(select(ProcessingAttempt).where(
                        ProcessingAttempt.tenant_id == tenant_id,
                        ProcessingAttempt.document_id == document_id,
                        ProcessingAttempt.attempt_number == number,
                    ))
                    if document is not None:
                        document.status = "failed"
                        document.last_error_code = code
                        document.last_error_message = f"Invoice persistence failed ({code})."
                    if attempt is not None:
                        attempt.status = "failed"
                        attempt.completed_at = datetime.now(timezone.utc)
                        attempt.duration_ms = elapsed_ms
                        attempt.error_code = code
                        attempt.error_message = f"Invoice persistence failed ({code})."
            return {"document_id": str(document_id), "status": "failed", "error_code": code, "attempt_number": number}
        return {
            "document_id": str(document_id),
            "status": "extracted" if status == "completed" else "needs_review",
            "invoice_id": str(current_invoice_id),
            "attempt_number": number,
        }

    def audit_storage(self, tenant_id: UUID) -> dict:
        with self.session_factory() as session:
            if get_tenant(session, tenant_id) is None:
                raise DocumentServiceError("Tenant was not found")
            database_ids = set(list_document_ids(session, tenant_id))
        storage_ids = set(self.storage.list_document_ids(tenant_id))
        return {
            "tenant_id": str(tenant_id),
            "missing_files": sorted((str(item) for item in database_ids - storage_ids)),
            "orphan_files": sorted((str(item) for item in storage_ids - database_ids)),
        }
