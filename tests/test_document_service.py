from types import SimpleNamespace
from uuid import uuid4

import pymupdf
import pytest

from app.config import Settings
from app.services.document_service import DocumentService, DocumentServiceError, _safe_filename
from app.storage.local import LocalDocumentStorage


def make_pdf() -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "invoice text")
    content = document.tobytes()
    document.close()
    return content


class FailingTransaction:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        if exc_type is None:
            raise RuntimeError("synthetic registration failure")
        return False


class FailingRegistrationSession:
    def __init__(self):
        self.scalar_calls = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        return False

    def begin(self):
        return FailingTransaction()

    def scalar(self, statement):
        self.scalar_calls += 1
        return SimpleNamespace(id=uuid4()) if self.scalar_calls == 1 else None

    def add_all(self, rows):
        pass


class FailingRegistrationFactory:
    def __init__(self):
        self.session = FailingRegistrationSession()

    def __call__(self):
        return self.session


def test_filename_paths_are_reduced_to_display_basename() -> None:
    assert _safe_filename(r"..\..\private\invoice.pdf") == "invoice.pdf"
    assert _safe_filename(r"C:\private\invoice.pdf") == "invoice.pdf"
    assert _safe_filename(r"\\server\share\invoice.pdf") == "invoice.pdf"


def test_corrupt_pdf_is_rejected_before_database_or_provider(tmp_path) -> None:
    def unexpected(*args, **kwargs):
        raise AssertionError("database or processor should not be called")

    storage = LocalDocumentStorage(tmp_path / "storage")
    service = DocumentService(unexpected, storage, Settings(_env_file=None), processor=unexpected)

    with pytest.raises(DocumentServiceError, match="readable PDF"):
        service.upload_and_process(uuid4(), "invoice.pdf", b"%PDF-corrupt")

    assert not (tmp_path / "storage").exists()


def test_registration_failure_removes_new_file(tmp_path) -> None:
    tenant_id = uuid4()
    storage = LocalDocumentStorage(tmp_path / "storage")
    service = DocumentService(
        FailingRegistrationFactory(), storage, Settings(_env_file=None), processor=lambda *args, **kwargs: None
    )

    with pytest.raises(RuntimeError, match="synthetic registration failure"):
        service.upload_and_process(tenant_id, "invoice.pdf", make_pdf())

    assert storage.list_document_ids(tenant_id) == []


def test_cleanup_failure_is_logged_without_hiding_registration_error(tmp_path, caplog) -> None:
    class CleanupFailureStorage(LocalDocumentStorage):
        def delete(self, tenant_id, document_id):
            raise OSError("synthetic cleanup failure")

    tenant_id = uuid4()
    storage = CleanupFailureStorage(tmp_path / "storage")
    service = DocumentService(
        FailingRegistrationFactory(), storage, Settings(_env_file=None), processor=lambda *args, **kwargs: None
    )

    with pytest.raises(RuntimeError, match="synthetic registration failure"):
        service.upload_and_process(tenant_id, "invoice.pdf", make_pdf())

    assert "orphan cleanup also failed" in caplog.text
    assert storage.list_document_ids(tenant_id)
