from io import BytesIO
import os
import subprocess
from uuid import uuid4

import pytest

from app.storage.local import LocalDocumentStorage


def pdf_bytes() -> bytes:
    import pymupdf

    document = pymupdf.open()
    document.new_page().insert_text((72, 72), "safe test PDF")
    content = document.tobytes()
    document.close()
    return content


def make_directory_symlink(link, target) -> None:
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError as exc:
        if os.name == "nt" and getattr(exc, "winerror", None) == 1314:
            result = subprocess.run(
                ["cmd.exe", "/c", "mklink", "/J", str(link), str(target)],
                capture_output=True,
                text=True,
                check=False,
            )
            if result.returncode == 0:
                return
        pytest.skip(f"directory symlink creation was refused by this operating system: {exc}")


def test_junction_is_detected_by_reparse_attributes_without_path_api(tmp_path, monkeypatch) -> None:
    if os.name != "nt":
        pytest.skip("Windows junction attribute fallback")
    target = tmp_path / "junction-target"
    target.mkdir()
    junction = tmp_path / "junction"
    result = subprocess.run(
        ["cmd.exe", "/c", "mklink", "/J", str(junction), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        pytest.skip(f"Windows junction creation was refused: {result.stderr or result.stdout}")

    # Simulate Python 3.10/3.11, where Path.is_junction() does not exist.
    monkeypatch.setattr(type(junction), "is_junction", lambda self: False, raising=False)

    assert LocalDocumentStorage._is_link(junction)


def test_valid_pdf_saves_with_opaque_key_and_round_trips(tmp_path) -> None:
    tenant_id, document_id = uuid4(), uuid4()
    content = pdf_bytes()
    storage = LocalDocumentStorage(tmp_path)

    key = storage.save(tenant_id, document_id, content)

    assert key == f"tenants/{tenant_id}/documents/{document_id}/source.pdf"
    assert "customer filename" not in key
    assert storage.exists(tenant_id, document_id)
    with storage.open(tenant_id, document_id) as handle:
        assert handle.read() == content
    assert storage.list_document_ids(tenant_id) == [document_id]


@pytest.mark.parametrize("content", [b"", b"not a PDF"])
def test_storage_rejects_empty_or_non_pdf_bytes(tmp_path, content: bytes) -> None:
    storage = LocalDocumentStorage(tmp_path)

    with pytest.raises(ValueError):
        storage.save(uuid4(), uuid4(), content)


def test_storage_enforces_maximum_size(tmp_path) -> None:
    storage = LocalDocumentStorage(tmp_path, max_bytes=5)

    with pytest.raises(ValueError, match="size limit"):
        storage.save(uuid4(), uuid4(), b"%PDF-oversize")


@pytest.mark.parametrize("key", [
    "../outside.pdf",
    "tenants/%2e%2e/documents/00000000-0000-0000-0000-000000000000/source.pdf",
    "C:\\outside\\source.pdf",
    "\\\\server\\share\\source.pdf",
    "/etc/passwd",
])
def test_storage_path_rejects_traversal_and_absolute_paths(tmp_path, key: str) -> None:
    with pytest.raises(ValueError):
        LocalDocumentStorage(tmp_path)._path(key)


def test_storage_access_is_scoped_by_tenant_and_document(tmp_path) -> None:
    tenant_a, tenant_b, document_id = uuid4(), uuid4(), uuid4()
    storage = LocalDocumentStorage(tmp_path)
    content = pdf_bytes()
    storage.save(tenant_a, document_id, content)

    assert storage.exists(tenant_a, document_id)
    assert not storage.exists(tenant_b, document_id)
    with pytest.raises(FileNotFoundError):
        storage.open(tenant_b, document_id)
    storage.delete(tenant_b, document_id)
    assert storage.exists(tenant_a, document_id)


def test_duplicate_object_save_never_overwrites_existing_file(tmp_path) -> None:
    tenant_id, document_id = uuid4(), uuid4()
    storage = LocalDocumentStorage(tmp_path)
    content = pdf_bytes()
    storage.save(tenant_id, document_id, content)

    with pytest.raises(FileExistsError):
        storage.save(tenant_id, document_id, pdf_bytes())
    with storage.open(tenant_id, document_id) as handle:
        assert handle.read() == content


def test_storage_id_arguments_must_be_uuids(tmp_path) -> None:
    storage = LocalDocumentStorage(tmp_path)

    with pytest.raises(ValueError, match="UUID"):
        storage.open("tenant-a", uuid4())


def test_listing_missing_tenant_documents_directory_returns_empty(tmp_path) -> None:
    assert LocalDocumentStorage(tmp_path).list_document_ids(uuid4()) == []


def test_tenant_storage_listing_rejects_tenant_symlink_escape(tmp_path) -> None:
    tenant_id = uuid4()
    outside = tmp_path.parent / f"{tmp_path.name}-outside"
    outside.mkdir()
    tenant_root = tmp_path / "tenants" / str(tenant_id)
    tenant_root.parent.mkdir(parents=True)
    make_directory_symlink(tenant_root, outside)

    with pytest.raises(ValueError, match="symlink|junction"):
        LocalDocumentStorage(tmp_path).list_document_ids(tenant_id)


def test_listing_rejects_tenant_symlink_to_another_tenant_inside_storage_root(tmp_path) -> None:
    tenant_a, tenant_b, document_b = uuid4(), uuid4(), uuid4()
    storage = LocalDocumentStorage(tmp_path)
    storage.save(tenant_b, document_b, pdf_bytes())
    tenant_a_root = tmp_path / "tenants" / str(tenant_a)
    tenant_a_root.parent.mkdir(parents=True, exist_ok=True)
    make_directory_symlink(tenant_a_root, tmp_path / "tenants" / str(tenant_b))

    with pytest.raises(ValueError, match="symlink|junction"):
        storage.list_document_ids(tenant_a)
    assert storage.list_document_ids(tenant_b) == [document_b]


def test_listing_rejects_documents_symlink_inside_storage_root(tmp_path) -> None:
    tenant_a, tenant_b, document_b = uuid4(), uuid4(), uuid4()
    storage = LocalDocumentStorage(tmp_path)
    storage.save(tenant_b, document_b, pdf_bytes())
    tenant_a_root = tmp_path / "tenants" / str(tenant_a)
    tenant_a_root.mkdir(parents=True)
    make_directory_symlink(tenant_a_root / "documents", tmp_path / "tenants" / str(tenant_b) / "documents")

    with pytest.raises(ValueError, match="symlink|junction"):
        storage.list_document_ids(tenant_a)


def test_listing_rejects_uuid_named_document_symlink_entry(tmp_path) -> None:
    tenant_a, tenant_b, document_b, linked_document_id = uuid4(), uuid4(), uuid4(), uuid4()
    storage = LocalDocumentStorage(tmp_path)
    storage.save(tenant_b, document_b, pdf_bytes())
    tenant_a_documents = tmp_path / "tenants" / str(tenant_a) / "documents"
    tenant_a_documents.mkdir(parents=True)
    linked_entry = tenant_a_documents / str(linked_document_id)
    make_directory_symlink(linked_entry, tmp_path / "tenants" / str(tenant_b) / "documents" / str(document_b))

    with pytest.raises(ValueError, match="symlink|junction"):
        storage.list_document_ids(tenant_a)


def test_streams_can_be_read_by_bounded_service_helper() -> None:
    from app.services.document_service import DocumentServiceError, _read_bounded_upload

    assert _read_bounded_upload(BytesIO(b"12345"), 5) == b"12345"
    with pytest.raises(DocumentServiceError, match="size limit"):
        _read_bounded_upload(BytesIO(b"123456"), 5)
