from uuid import UUID

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.db.models import Document, ProcessingAttempt
from app.repositories.tenants import _require_tenant_id


def find_by_hash(session: Session, tenant_id: UUID, sha256: str) -> Document | None:
    tenant_id = _require_tenant_id(tenant_id)
    return session.scalar(select(Document).where(Document.tenant_id == tenant_id, Document.sha256 == sha256).order_by(Document.created_at).limit(1))


def get_document(session: Session, tenant_id: UUID, document_id: UUID) -> Document | None:
    tenant_id = _require_tenant_id(tenant_id)
    return session.scalar(select(Document).where(Document.tenant_id == tenant_id, Document.id == document_id))


def list_documents(session: Session, tenant_id: UUID, limit: int = 100) -> list[Document]:
    tenant_id = _require_tenant_id(tenant_id)
    if limit < 1:
        return []
    return list(session.scalars(select(Document).where(Document.tenant_id == tenant_id).order_by(Document.created_at.desc()).limit(limit)))


def list_document_ids(session: Session, tenant_id: UUID) -> list[UUID]:
    tenant_id = _require_tenant_id(tenant_id)
    return list(session.scalars(select(Document.id).where(Document.tenant_id == tenant_id)))


def next_attempt_number(session: Session, tenant_id: UUID, document_id: UUID) -> int:
    tenant_id = _require_tenant_id(tenant_id)
    latest = session.scalar(select(func.max(ProcessingAttempt.attempt_number)).where(
        ProcessingAttempt.tenant_id == tenant_id,
        ProcessingAttempt.document_id == document_id,
    ))
    return (latest or 0) + 1


def list_attempts(session: Session, tenant_id: UUID, document_id: UUID) -> list[ProcessingAttempt]:
    tenant_id = _require_tenant_id(tenant_id)

    return list(session.scalars(select(ProcessingAttempt).where(
        ProcessingAttempt.tenant_id == tenant_id, ProcessingAttempt.document_id == document_id
    ).order_by(ProcessingAttempt.attempt_number)))


def update_document_status(session: Session, tenant_id: UUID, document_id: UUID, status: str) -> bool:
    tenant_id = _require_tenant_id(tenant_id)
    allowed = {"uploaded", "processing", "extracted", "needs_review", "approved", "failed"}
    if status not in allowed:
        raise ValueError("Unsupported document status")
    result = session.execute(
        update(Document)
        .where(Document.tenant_id == tenant_id, Document.id == document_id)
        .values(status=status)
    )
    return result.rowcount == 1


def delete_document_record(session: Session, tenant_id: UUID, document_id: UUID) -> bool:
    """Delete only a tenant-scoped database row; storage cleanup is a service concern."""
    tenant_id = _require_tenant_id(tenant_id)
    result = session.execute(
        delete(Document).where(Document.tenant_id == tenant_id, Document.id == document_id)
    )
    return result.rowcount == 1
