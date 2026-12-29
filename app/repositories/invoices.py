from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

from app.db.models import Invoice
from app.repositories.tenants import _require_tenant_id


def get_invoice(session: Session, tenant_id: UUID, invoice_id: UUID) -> Invoice | None:
    tenant_id = _require_tenant_id(tenant_id)
    return session.scalar(select(Invoice).options(selectinload(Invoice.items), selectinload(Invoice.taxes)).where(
        Invoice.tenant_id == tenant_id, Invoice.id == invoice_id
    ))


def get_invoice_for_document(session: Session, tenant_id: UUID, document_id: UUID) -> Invoice | None:
    tenant_id = _require_tenant_id(tenant_id)
    return session.scalar(select(Invoice).where(Invoice.tenant_id == tenant_id, Invoice.document_id == document_id))


def list_invoices(session: Session, tenant_id: UUID, limit: int = 100) -> list[Invoice]:
    tenant_id = _require_tenant_id(tenant_id)
    if limit < 1:
        return []
    return list(session.scalars(select(Invoice).options(selectinload(Invoice.items), selectinload(Invoice.taxes)).where(
        Invoice.tenant_id == tenant_id
    ).order_by(Invoice.created_at.desc()).limit(limit)))


def update_invoice_number(session: Session, tenant_id: UUID, invoice_id: UUID, invoice_number: str | None) -> bool:
    tenant_id = _require_tenant_id(tenant_id)
    result = session.execute(
        update(Invoice)
        .where(Invoice.tenant_id == tenant_id, Invoice.id == invoice_id)
        .values(invoice_number=invoice_number)
    )
    return result.rowcount == 1


def delete_invoice(session: Session, tenant_id: UUID, invoice_id: UUID) -> bool:
    tenant_id = _require_tenant_id(tenant_id)
    result = session.execute(delete(Invoice).where(Invoice.tenant_id == tenant_id, Invoice.id == invoice_id))
    return result.rowcount == 1
