from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Tenant


def _require_tenant_id(tenant_id: UUID) -> UUID:
    if not isinstance(tenant_id, UUID):
        raise ValueError("tenant_id must be a UUID")
    return tenant_id


def create_tenant(session: Session, name: str, slug: str | None = None) -> Tenant:
    tenant = Tenant(name=name, slug=slug)
    session.add(tenant)
    session.flush()
    return tenant


def get_tenant(session: Session, tenant_id: UUID) -> Tenant | None:
    tenant_id = _require_tenant_id(tenant_id)
    return session.scalar(select(Tenant).where(Tenant.id == tenant_id))
