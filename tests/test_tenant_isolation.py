"""Opt-in PostgreSQL tenant boundary tests; no development DB is used by default."""

from __future__ import annotations

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import pymupdf
from sqlalchemy import create_engine, delete, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.engine import make_url

from app.db.models import (
    Document,
    Invoice,
    InvoiceLineItem,
    InvoiceTaxDetail,
    ProcessingAttempt,
    Tenant,
    ValidationFinding,
)
from app.repositories.documents import (
    delete_document_record,
    get_document,
    list_attempts,
    list_documents,
    update_document_status,
)
from app.repositories.invoices import (
    delete_invoice,
    get_invoice,
    get_invoice_for_document,
    list_invoices,
    update_invoice_number,
)
from app.repositories.tenants import create_tenant
from app.services.document_service import DocumentService, DocumentServiceError
from app.config import Settings
from app.storage.local import LocalDocumentStorage


pytestmark = pytest.mark.postgres
ALEMBIC_HEAD = "20261229_0001"


@pytest.fixture
def pg_sessions():
    url_text = os.environ.get("M3_TEST_DATABASE_URL")
    if not url_text:
        pytest.skip("Set M3_TEST_DATABASE_URL to an isolated PostgreSQL database ending in _test")
    url = make_url(url_text)
    if not url.drivername.startswith("postgresql"):
        pytest.fail("M3_TEST_DATABASE_URL must use PostgreSQL")
    if not url.database or not url.database.lower().endswith("_test"):
        pytest.fail("Refusing tenant tests unless the database name ends in _test")

    engine = create_engine(url, pool_pre_ping=True)
    connection = engine.connect()
    outer_transaction = connection.begin()
    factory = sessionmaker(bind=connection, expire_on_commit=False, join_transaction_mode="create_savepoint")
    try:
        with factory() as session:
            revision = session.execute(text("SELECT version_num FROM alembic_version")).scalar_one_or_none()
            if revision != ALEMBIC_HEAD:
                pytest.fail(f"Test database must be migrated to Alembic head {ALEMBIC_HEAD}; found {revision!r}")
            session.commit()
        yield factory
    finally:
        outer_transaction.rollback()
        connection.close()
        engine.dispose()


def add_tenant(session, label: str) -> Tenant:
    return create_tenant(session, f"Isolation {label} {uuid4()}")


def add_document(session, tenant_id, label: str) -> Document:
    token = uuid4().hex
    document = Document(
        tenant_id=tenant_id,
        original_filename=f"{label}.pdf",
        storage_key=f"tenants/{tenant_id}/documents/{uuid4()}/source.pdf",
        content_type="application/pdf",
        file_size_bytes=10,
        sha256=hashlib.sha256(token.encode()).hexdigest(),
        document_type="unknown",
        status="uploaded",
    )
    session.add(document)
    session.flush()
    return document


def add_invoice(session, tenant_id, document_id) -> Invoice:
    invoice = Invoice(
        tenant_id=tenant_id,
        document_id=document_id,
        document_type="purchase_invoice",
        payment_status="unknown",
    )
    session.add(invoice)
    session.flush()
    return invoice


def make_pdf(text_value: str = "Test invoice document") -> bytes:
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), text_value)
    content = pdf.tobytes()
    pdf.close()
    return content


def mock_result(status: str = "needs_review", invoice_number: str = "TEST-001", findings=None) -> dict:
    return {
        "processing_status": status,
        "invoice": {
            "document_type": "purchase_invoice",
            "invoice_number": invoice_number,
            "invoice_date": "2025-01-01",
            "currency": "USD",
            "subtotal": "10.00",
            "total_amount": "10.00",
            "supplier": {"name": "Test supplier"},
            "items": [
                {"description": "Test item", "quantity": "1", "unit_price": "10.00", "line_total": "10.00"},
                {"description": "Zero adjustment", "quantity": "0", "unit_price": "0.00", "line_total": "0.00"},
            ],
            "tax_details": [
                {"tax_type": "VAT", "rate": "0.00", "amount": "0.00"},
                {"tax_type": "Local tax", "rate": "0.00", "amount": "0.00"},
            ],
        },
        "validation_findings": findings or [],
        "pdf_page_count": 1,
        "pages_sent_to_model": [1],
        "model_name": "mock",
    }


def reject_in_savepoint(session, row) -> None:
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            session.add(row)
            session.flush()


def test_tenant_scoped_reads_updates_and_deletes(pg_sessions) -> None:
    tenant_a_id, tenant_b_id = uuid4(), uuid4()
    with pg_sessions.begin() as session:
        tenant_a = add_tenant(session, "A")
        tenant_b = add_tenant(session, "B")
        tenant_a_id, tenant_b_id = tenant_a.id, tenant_b.id
        document_a = add_document(session, tenant_a.id, "a")
        document_b = add_document(session, tenant_b.id, "b")
        invoice_a = add_invoice(session, tenant_a.id, document_a.id)
        invoice_b = add_invoice(session, tenant_b.id, document_b.id)
        document_a_id, document_b_id = document_a.id, document_b.id
        invoice_a_id, invoice_b_id = invoice_a.id, invoice_b.id

        assert get_document(session, tenant_a.id, document_a.id).id == document_a.id
        assert get_document(session, tenant_a.id, document_b.id) is None
        assert get_document(session, tenant_b.id, document_a.id) is None
        assert get_invoice(session, tenant_a.id, invoice_a.id).id == invoice_a.id
        assert get_invoice(session, tenant_a.id, invoice_b.id) is None
        assert get_invoice(session, tenant_b.id, invoice_a.id) is None
        assert get_invoice_for_document(session, tenant_a.id, document_b.id) is None
        assert {item.tenant_id for item in list_documents(session, tenant_a.id)} == {tenant_a.id}
        assert {item.tenant_id for item in list_invoices(session, tenant_a.id)} == {tenant_a.id}

        assert update_document_status(session, tenant_a.id, document_a.id, "approved")
        assert not update_document_status(session, tenant_a.id, document_b.id, "approved")
        assert get_document(session, tenant_b.id, document_b.id).status == "uploaded"
        assert update_invoice_number(session, tenant_a.id, invoice_a.id, "SAFE-UPDATE")
        assert not update_invoice_number(session, tenant_a.id, invoice_b.id, "CROSS-TENANT")
        assert get_invoice(session, tenant_b.id, invoice_b.id).invoice_number is None

        assert not delete_document_record(session, tenant_a.id, document_b.id)
        assert get_document(session, tenant_b.id, document_b.id) is not None
        assert not delete_invoice(session, tenant_a.id, invoice_b.id)
        assert get_invoice(session, tenant_b.id, invoice_b.id) is not None
        assert delete_invoice(session, tenant_a.id, invoice_a.id)
        assert delete_document_record(session, tenant_a.id, document_a.id)

    with pg_sessions() as session:
        assert get_document(session, tenant_b_id, document_b_id) is not None
        assert get_invoice(session, tenant_b_id, invoice_b_id) is not None
        assert get_document(session, tenant_a_id, document_a_id) is None
        assert get_invoice(session, tenant_a_id, invoice_a_id) is None


def test_unknown_and_missing_tenant_context_fail_closed(pg_sessions) -> None:
    with pg_sessions() as session:
        unknown_id = uuid4()
        object_id = uuid4()
        assert get_document(session, unknown_id, object_id) is None
        assert get_invoice(session, unknown_id, object_id) is None
        assert list_documents(session, unknown_id) == []
        assert list_invoices(session, unknown_id) == []
        assert list_attempts(session, unknown_id, object_id) == []
        assert not update_document_status(session, unknown_id, object_id, "approved")
        assert not update_invoice_number(session, unknown_id, object_id, "X")
        assert not delete_document_record(session, unknown_id, object_id)
        assert not delete_invoice(session, unknown_id, object_id)
        for scoped_call in (
            lambda: get_document(session, None, object_id),
            lambda: list_documents(session, None),
            lambda: get_invoice(session, None, object_id),
            lambda: list_invoices(session, None),
            lambda: list_attempts(session, None, object_id),
        ):
            with pytest.raises(ValueError, match="tenant_id"):
                scoped_call()


def test_postgres_composite_foreign_keys_reject_cross_tenant_relationships(pg_sessions) -> None:
    with pg_sessions() as session:
        tenant_a, tenant_b = add_tenant(session, "FK-A"), add_tenant(session, "FK-B")
        document_a = add_document(session, tenant_a.id, "fk-a")
        invoice_a = add_invoice(session, tenant_a.id, document_a.id)
        attempt_a = ProcessingAttempt(
            tenant_id=tenant_a.id,
            document_id=document_a.id,
            attempt_number=1,
            status="completed",
            provider="test",
        )
        session.add(attempt_a)
        session.flush()

        reject_in_savepoint(session, Document(
            tenant_id=uuid4(), original_filename="unknown.pdf", storage_key=f"unknown/{uuid4()}",
            content_type="application/pdf", file_size_bytes=1, sha256=hashlib.sha256(b"x").hexdigest(),
            document_type="unknown", status="uploaded",
        ))
        reject_in_savepoint(session, Invoice(
            tenant_id=tenant_b.id, document_id=document_a.id,
            document_type="purchase_invoice", payment_status="unknown",
        ))
        reject_in_savepoint(session, InvoiceLineItem(
            tenant_id=tenant_b.id, invoice_id=invoice_a.id, line_number=1,
        ))
        reject_in_savepoint(session, InvoiceTaxDetail(
            tenant_id=tenant_b.id, invoice_id=invoice_a.id, line_number=1, tax_type="VAT",
        ))
        reject_in_savepoint(session, ProcessingAttempt(
            tenant_id=tenant_b.id, document_id=document_a.id, attempt_number=1,
            status="running", provider="test",
        ))
        reject_in_savepoint(session, ValidationFinding(
            tenant_id=tenant_b.id, processing_attempt_id=attempt_a.id,
            code="test", severity="warning", message="test",
        ))

        assert session.scalar(select(Invoice.id).where(Invoice.id == invoice_a.id)) == invoice_a.id
        assert session.scalar(select(ProcessingAttempt.id).where(ProcessingAttempt.id == attempt_a.id)) == attempt_a.id


@pytest.mark.parametrize("processing_status, expected_document_status", [
    ("completed", "extracted"),
    ("needs_review", "needs_review"),
])
def test_ingestion_propagates_trusted_tenant_without_provider_call(
    pg_sessions, tmp_path, processing_status, expected_document_status
) -> None:
    with pg_sessions.begin() as session:
        tenant_a, tenant_b = add_tenant(session, "ingest-A"), add_tenant(session, "ingest-B")
        tenant_a_id, tenant_b_id = tenant_a.id, tenant_b.id

    pdf_bytes = make_pdf()
    calls = []

    def processor(path, settings):
        calls.append(path)
        return mock_result(
            processing_status,
            findings=[{"code": "test_warning", "severity": "warning", "message": "test finding"}],
        )

    service = DocumentService(
        pg_sessions,
        LocalDocumentStorage(tmp_path, max_bytes=1_000_000),
        settings=Settings(_env_file=None),
        processor=processor,
    )
    result = service.upload_and_process(tenant_a_id, "safe.pdf", pdf_bytes)
    assert result["status"] == expected_document_status
    assert len(calls) == 1
    assert not calls[0].exists()

    with pg_sessions() as session:
        document_id = UUID(result["document_id"])
        document = get_document(session, tenant_a_id, document_id)
        assert document is not None
        invoice = get_invoice_for_document(session, tenant_a_id, document.id)
        assert invoice is not None
        assert invoice.tenant_id == tenant_a_id
        assert all(item.tenant_id == tenant_a_id for item in invoice.items)
        assert all(item.tenant_id == tenant_a_id for item in invoice.taxes)
        assert [item.line_number for item in invoice.items] == [1, 2]
        assert [item.line_number for item in invoice.taxes] == [1, 2]
        assert invoice.items[0].line_total == Decimal("10.0000")
        assert invoice.taxes[0].rate == Decimal("0.000000")
        attempts = list_attempts(session, tenant_a_id, document.id)
        assert len(attempts) == 1
        findings = list(session.scalars(select(ValidationFinding).where(
            ValidationFinding.tenant_id == tenant_a_id,
            ValidationFinding.processing_attempt_id == attempts[0].id,
        )))
        assert len(findings) == 1
        assert findings[0].code == "test_warning"

    with pytest.raises(DocumentServiceError, match="not found for this tenant"):
        service.retry(tenant_b_id, document_id)
    assert len(calls) == 1


def test_tenant_duplicate_policy_is_scoped_and_does_not_overwrite(pg_sessions, tmp_path) -> None:
    with pg_sessions.begin() as session:
        tenant_a, tenant_b = add_tenant(session, "dup-A"), add_tenant(session, "dup-B")
        tenant_a_id, tenant_b_id = tenant_a.id, tenant_b.id

    calls = []

    def processor(path, settings):
        calls.append(path)
        return mock_result()

    storage = LocalDocumentStorage(tmp_path, max_bytes=1_000_000)
    service = DocumentService(pg_sessions, storage, Settings(_env_file=None), processor)
    pdf_a = make_pdf("first content")
    first = service.upload_and_process(tenant_a_id, "same-name.pdf", pdf_a)
    reused = service.upload_and_process(tenant_a_id, "renamed.pdf", pdf_a)
    assert reused["duplicate"] is True
    assert reused["document_id"] == first["document_id"]
    assert len(calls) == 1
    assert storage.list_document_ids(tenant_a_id) == [UUID(first["document_id"])]

    different_content = service.upload_and_process(tenant_a_id, "same-name.pdf", make_pdf("second content"))
    assert different_content["document_id"] != first["document_id"]
    other_tenant = service.upload_and_process(tenant_b_id, "same-name.pdf", pdf_a)
    assert other_tenant["document_id"] != first["document_id"]
    explicit_duplicate = service.upload_and_process(tenant_a_id, "same-name.pdf", pdf_a, allow_duplicate=True)
    assert explicit_duplicate["document_id"] != first["document_id"]
    assert explicit_duplicate["duplicate"] is False
    assert len(calls) == 4


def test_concurrent_same_tenant_uploads_register_one_document(pg_sessions, tmp_path) -> None:
    engine = pg_sessions.kw["bind"].engine
    independent_sessions = sessionmaker(bind=engine, expire_on_commit=False)
    with independent_sessions.begin() as session:
        tenant = add_tenant(session, "concurrent-duplicate")
        tenant_id = tenant.id

    processor_calls = []
    storage = LocalDocumentStorage(tmp_path, max_bytes=1_000_000)
    service = DocumentService(
        independent_sessions,
        storage,
        Settings(_env_file=None),
        lambda path, settings: (processor_calls.append(path), mock_result("completed"))[1],
    )
    content = make_pdf("same concurrent bytes")
    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            futures = [
                executor.submit(service.upload_and_process, tenant_id, "parallel.pdf", content)
                for _ in range(2)
            ]
            results = [future.result(timeout=15) for future in futures]
        assert len({result["document_id"] for result in results}) == 1
        assert sorted(result["duplicate"] for result in results) == [False, True]
        assert len(processor_calls) == 1
        assert len(storage.list_document_ids(tenant_id)) == 1
        with independent_sessions() as session:
            assert session.scalar(select(func.count()).select_from(Document).where(Document.tenant_id == tenant_id)) == 1
            assert session.scalar(select(func.count()).select_from(Invoice).where(Invoice.tenant_id == tenant_id)) == 1
    finally:
        with independent_sessions.begin() as session:
            session.execute(delete(Tenant).where(Tenant.id == tenant_id))


def test_retry_increments_attempts_and_keeps_one_invoice(pg_sessions, tmp_path) -> None:
    with pg_sessions.begin() as session:
        tenant = add_tenant(session, "retry")
        tenant_id = tenant.id

    results = [RuntimeError("provider offline"), mock_result("completed", "RETRIED-002")]
    calls = []

    def processor(path, settings):
        calls.append(path)
        outcome = results.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    storage = LocalDocumentStorage(tmp_path, max_bytes=1_000_000)
    service = DocumentService(pg_sessions, storage, Settings(_env_file=None), processor)
    uploaded = service.upload_and_process(tenant_id, "retry.pdf", make_pdf())
    assert uploaded["status"] == "failed"
    document_id = UUID(uploaded["document_id"])
    assert storage.exists(tenant_id, document_id)

    retried = service.retry(tenant_id, document_id)
    assert retried["status"] == "extracted"
    assert retried["attempt_number"] == 2
    assert len(calls) == 2
    assert all(not path.exists() for path in calls)
    with pg_sessions() as session:
        assert [attempt.attempt_number for attempt in list_attempts(session, tenant_id, document_id)] == [1, 2]
        invoice = get_invoice_for_document(session, tenant_id, document_id)
        assert invoice is not None
        assert invoice.invoice_number == "RETRIED-002"
        assert len(list_invoices(session, tenant_id)) == 1


def test_failed_retry_preserves_previous_invoice_and_source(pg_sessions, tmp_path) -> None:
    with pg_sessions.begin() as session:
        tenant = add_tenant(session, "retry-keep")
        tenant_id = tenant.id

    outcomes = [mock_result("completed", "FIRST-001"), RuntimeError("provider offline")]

    def processor(path, settings):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    storage = LocalDocumentStorage(tmp_path, max_bytes=1_000_000)
    service = DocumentService(pg_sessions, storage, Settings(_env_file=None), processor)
    uploaded = service.upload_and_process(tenant_id, "keep.pdf", make_pdf())
    document_id = UUID(uploaded["document_id"])
    invoice_id = UUID(uploaded["invoice_id"])
    failed_retry = service.retry(tenant_id, document_id)
    assert failed_retry["status"] == "failed"
    assert storage.exists(tenant_id, document_id)

    with pg_sessions() as session:
        invoices = list_invoices(session, tenant_id)
        assert len(invoices) == 1
        assert invoices[0].id == invoice_id
        assert invoices[0].invoice_number == "FIRST-001"
        attempts = list_attempts(session, tenant_id, document_id)
        assert [attempt.status for attempt in attempts] == ["completed", "failed"]


def test_provider_failure_keeps_registered_document_and_source(pg_sessions, tmp_path) -> None:
    with pg_sessions.begin() as session:
        tenant = add_tenant(session, "provider-failure")
        tenant_id = tenant.id

    storage = LocalDocumentStorage(tmp_path, max_bytes=1_000_000)
    calls = []

    def processor(path, settings):
        calls.append(path)
        raise TimeoutError("synthetic provider timeout")

    service = DocumentService(pg_sessions, storage, Settings(_env_file=None), processor)
    result = service.upload_and_process(tenant_id, "provider-failure.pdf", make_pdf())
    document_id = UUID(result["document_id"])

    assert result["status"] == "failed"
    assert storage.exists(tenant_id, document_id)
    assert len(calls) == 1
    assert not calls[0].exists()
    with pg_sessions() as session:
        document = get_document(session, tenant_id, document_id)
        attempts = list_attempts(session, tenant_id, document_id)
        assert document.status == "failed"
        assert len(attempts) == 1
        assert attempts[0].status == "failed"
        assert get_invoice_for_document(session, tenant_id, document_id) is None


def test_invoice_persistence_failure_rolls_back_invoice_children_and_findings(pg_sessions, tmp_path) -> None:
    with pg_sessions.begin() as session:
        tenant = add_tenant(session, "persistence-failure")
        tenant_id = tenant.id

    storage = LocalDocumentStorage(tmp_path, max_bytes=1_000_000)
    outputs = [
        mock_result(findings=[{"code": "missing_message", "severity": "warning"}]),
        mock_result("completed", "RECOVERED-001"),
    ]

    def processor(path, settings):
        return outputs.pop(0)

    service = DocumentService(
        pg_sessions,
        storage,
        Settings(_env_file=None),
        processor,
    )
    result = service.upload_and_process(tenant_id, "persist-failure.pdf", make_pdf())
    document_id = UUID(result["document_id"])

    assert result["status"] == "failed"
    assert result["error_code"] == "KeyError"
    assert storage.exists(tenant_id, document_id)
    with pg_sessions() as session:
        assert get_invoice_for_document(session, tenant_id, document_id) is None
        attempts = list_attempts(session, tenant_id, document_id)
        assert len(attempts) == 1
        assert attempts[0].status == "failed"
        assert session.scalar(select(ValidationFinding.id).where(
            ValidationFinding.tenant_id == tenant_id,
            ValidationFinding.processing_attempt_id == attempts[0].id,
        )) is None

    recovered = service.retry(tenant_id, document_id)
    assert recovered["status"] == "extracted"
    assert recovered["attempt_number"] == 2
    with pg_sessions() as session:
        assert get_invoice_for_document(session, tenant_id, document_id).invoice_number == "RECOVERED-001"
        assert [item.status for item in list_attempts(session, tenant_id, document_id)] == ["failed", "completed"]


def test_textless_pdf_is_stored_for_review_without_calling_processor(pg_sessions, tmp_path) -> None:
    with pg_sessions.begin() as session:
        tenant = add_tenant(session, "textless")
        tenant_id = tenant.id
    pdf = pymupdf.open()
    pdf.new_page()
    content = pdf.tobytes()
    pdf.close()
    calls = []
    storage = LocalDocumentStorage(tmp_path, max_bytes=1_000_000)
    service = DocumentService(
        pg_sessions, storage, Settings(_env_file=None),
        lambda *args, **kwargs: calls.append(True),
    )

    result = service.upload_and_process(tenant_id, "scanned.pdf", content)
    document_id = UUID(result["document_id"])

    assert result["status"] == "needs_review"
    assert result["error_code"] == "needs_ocr"
    assert calls == []
    assert storage.exists(tenant_id, document_id)
    with pg_sessions() as session:
        document = get_document(session, tenant_id, document_id)
        attempt = list_attempts(session, tenant_id, document_id)[0]
        assert document.pages_with_text == 0
        assert attempt.status == "needs_review"
        assert attempt.error_code == "needs_ocr"


def test_retry_marks_missing_source_file_and_audit_detects_it(pg_sessions, tmp_path) -> None:
    with pg_sessions.begin() as session:
        tenant = add_tenant(session, "missing-source")
        tenant_id = tenant.id

    storage = LocalDocumentStorage(tmp_path, max_bytes=1_000_000)
    service = DocumentService(
        pg_sessions,
        storage,
        Settings(_env_file=None),
        lambda path, settings: mock_result("completed"),
    )
    uploaded = service.upload_and_process(tenant_id, "source.pdf", make_pdf())
    document_id = UUID(uploaded["document_id"])
    storage.delete(tenant_id, document_id)

    result = service.retry(tenant_id, document_id)

    assert result["status"] == "failed"
    assert result["error_code"] == "source_file_missing"
    assert service.audit_storage(tenant_id)["missing_files"] == [str(document_id)]
    with pg_sessions() as session:
        attempts = list_attempts(session, tenant_id, document_id)
        assert [item.status for item in attempts] == ["completed", "failed"]


def test_interrupted_processing_requires_explicit_manual_recovery(pg_sessions, tmp_path) -> None:
    with pg_sessions.begin() as session:
        tenant = add_tenant(session, "recovery")
        tenant_id = tenant.id

    service = DocumentService(
        pg_sessions,
        LocalDocumentStorage(tmp_path, max_bytes=1_000_000),
        Settings(_env_file=None),
        lambda path, settings: mock_result("completed"),
    )
    uploaded = service.upload_and_process(tenant_id, "recover.pdf", make_pdf())
    document_id = UUID(uploaded["document_id"])
    with pg_sessions.begin() as session:
        document = get_document(session, tenant_id, document_id)
        document.status = "processing"
        session.add(ProcessingAttempt(
            tenant_id=tenant_id, document_id=document_id, attempt_number=2,
            status="running", provider="test",
        ))

    with pytest.raises(DocumentServiceError, match="already processing"):
        service.retry(tenant_id, document_id)
    recovered = service.retry(tenant_id, document_id, recover_interrupted=True)
    assert recovered["status"] == "extracted", recovered
    assert recovered["attempt_number"] == 3
    with pg_sessions() as session:
        attempts = list_attempts(session, tenant_id, document_id)
        assert [attempt.status for attempt in attempts] == ["completed", "failed", "completed"]
        assert attempts[1].error_code == "interrupted_process"
        assert len(list_invoices(session, tenant_id)) == 1


def test_storage_audit_reports_missing_and_orphan_files(pg_sessions, tmp_path) -> None:
    with pg_sessions.begin() as session:
        tenant = add_tenant(session, "audit")
        tenant_id = tenant.id
        missing_document = add_document(session, tenant_id, "missing")
        missing_id = missing_document.id

    storage = LocalDocumentStorage(tmp_path, max_bytes=1_000_000)
    orphan_id = uuid4()
    storage.save(tenant_id, orphan_id, make_pdf("orphan"))
    service = DocumentService(pg_sessions, storage, Settings(_env_file=None), lambda *args, **kwargs: None)

    report = service.audit_storage(tenant_id)

    assert report == {
        "tenant_id": str(tenant_id),
        "missing_files": [str(missing_id)],
        "orphan_files": [str(orphan_id)],
    }
