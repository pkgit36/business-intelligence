from uuid import uuid4

import pytest

from app.repositories.documents import (
    delete_document_record,
    find_by_hash,
    get_document,
    list_attempts,
    list_documents,
    next_attempt_number,
    update_document_status,
)
from app.repositories.invoices import (
    delete_invoice,
    get_invoice,
    get_invoice_for_document,
    list_invoices,
    update_invoice_number,
)
from app.repositories.tenants import get_tenant


@pytest.mark.parametrize("method, extra", [
    (get_tenant, ()),
    (get_document, (uuid4(),)),
    (list_documents, ()),
    (find_by_hash, ("0" * 64,)),
    (next_attempt_number, (uuid4(),)),
    (list_attempts, (uuid4(),)),
    (update_document_status, (uuid4(), "approved")),
    (delete_document_record, (uuid4(),)),
    (get_invoice, (uuid4(),)),
    (get_invoice_for_document, (uuid4(),)),
    (list_invoices, ()),
    (update_invoice_number, (uuid4(), "INV-1")),
    (delete_invoice, (uuid4(),)),
])
def test_tenant_repositories_reject_missing_tenant_before_query(method, extra) -> None:
    with pytest.raises(ValueError, match="tenant_id"):
        method(None, None, *extra)
