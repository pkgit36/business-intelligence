"""Safe local filesystem storage with generated tenant/document keys."""

import stat
from pathlib import Path
from uuid import UUID


class LocalDocumentStorage:
    def __init__(self, root: str | Path, max_bytes: int = 20_971_520):
        if max_bytes < 1:
            raise ValueError("max_bytes must be greater than zero")
        self.root = Path(root).expanduser().resolve()
        self.max_bytes = max_bytes

    @staticmethod
    def key_for(tenant_id: UUID, document_id: UUID) -> str:
        if not isinstance(tenant_id, UUID) or not isinstance(document_id, UUID):
            raise ValueError("Tenant and document IDs must be UUID values")
        return f"tenants/{UUID(str(tenant_id))}/documents/{UUID(str(document_id))}/source.pdf"

    def _path(self, storage_key: str) -> Path:
        parts = Path(storage_key).parts
        if len(parts) != 5 or parts[0] != "tenants" or parts[2] != "documents" or parts[4] != "source.pdf":
            raise ValueError("Invalid generated storage key")
        UUID(parts[1])
        UUID(parts[3])
        return self._safe_resolve(parts)

    @staticmethod
    def _is_link(path: Path) -> bool:
        if path.is_symlink():
            return True

        is_junction = getattr(path, "is_junction", None)
        if is_junction is not None and is_junction():
            return True

        try:
            attributes = getattr(path.lstat(), "st_file_attributes", 0)
        except FileNotFoundError:
            return False
        reparse_point = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0)
        return bool(reparse_point and attributes & reparse_point)

    def _safe_resolve(self, parts: tuple[str, ...]) -> Path:
        """Resolve a root-relative path only after rejecting links in its ancestry."""
        current = self.root
        for part in parts:
            current = current / part
            if self._is_link(current):
                raise ValueError("Storage paths cannot contain symlinks or junctions")

        candidate = current.resolve()
        if not candidate.is_relative_to(self.root):
            raise ValueError("Storage key resolves outside the configured storage root")
        if candidate.relative_to(self.root) != Path(*parts):
            raise ValueError("Storage path does not resolve to its expected location")
        return candidate

    def save(self, tenant_id: UUID, document_id: UUID, content: bytes) -> str:
        if len(content) > self.max_bytes:
            raise ValueError("PDF exceeds the configured upload size limit")
        if not content.startswith(b"%PDF-"):
            raise ValueError("Upload does not have a PDF signature")
        key = self.key_for(tenant_id, document_id)
        destination = self._path(key)
        destination.parent.mkdir(parents=True, exist_ok=True)
        handle = destination.open("xb")
        try:
            with handle:
                handle.write(content)
        except Exception:
            destination.unlink(missing_ok=True)
            raise
        return key

    def open(self, tenant_id: UUID, document_id: UUID):
        return self._path(self.key_for(tenant_id, document_id)).open("rb")

    def delete(self, tenant_id: UUID, document_id: UUID) -> None:
        self._path(self.key_for(tenant_id, document_id)).unlink(missing_ok=True)

    def exists(self, tenant_id: UUID, document_id: UUID) -> bool:
        return self._path(self.key_for(tenant_id, document_id)).is_file()

    def list_document_ids(self, tenant_id: UUID) -> list[UUID]:
        if not isinstance(tenant_id, UUID):
            raise ValueError("tenant_id must be a UUID")
        documents_root = self._safe_resolve(("tenants", str(tenant_id), "documents"))
        if not documents_root.exists():
            return []
        found: list[UUID] = []
        for entry in documents_root.iterdir():
            if self._is_link(entry):
                raise ValueError("Storage paths cannot contain symlinks or junctions")
            try:
                document_id = UUID(entry.name)
            except ValueError:
                continue
            key = self.key_for(tenant_id, document_id)
            if self._path(key).is_file():
                found.append(document_id)
        return sorted(found, key=str)
