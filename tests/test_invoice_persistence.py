from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest

from app.db.models import InvoiceLineItem, InvoiceTaxDetail, ValidationFinding
from app.invoice_schema import InvoiceExtraction
from app.services.invoice_persistence import persist_extraction


@pytest.fixture
def extraction() -> InvoiceExtraction:
    return InvoiceExtraction.model_validate({
        "document_type": "purchase_invoice",
        "invoice_number": "INV-1042",
        "invoice_date": "2025-02-12",
        "due_date": None,
        "currency": "USD",
        "subtotal": "125.50",
        "tax_total": "10.04",
        "discount_total": None,
        "shipping_total": "5.00",
        "total_amount": "140.54",
        "payment_status": "unknown",
        "supplier": {"name": "Northwind Supplies", "tax_id": "US-123"},
        "buyer": {"name": "Contoso", "email": None},
        "items": [
            {"description": "Paper", "quantity": "2", "unit_price": "62.75", "line_total": "125.50"}
        ],
        "tax_details": [{"tax_type": "Sales tax", "rate": "0.08", "amount": "10.04"}],
        "evidence": [{"field_name": "invoice_number", "page_number": 1, "source_text": "INV-1042"}],
    })


def test_maps_one_dictionary_finding(extraction: InvoiceExtraction) -> None:
    tenant_id = uuid4()
    document_id = uuid4()
    attempt_id = uuid4()
    finding = {"code": "missing_currency", "severity": "warning", "message": "Currency is unclear."}

    _, persisted = persist_extraction(tenant_id, document_id, attempt_id, extraction, [finding])

    assert len(persisted) == 1
    assert isinstance(persisted[0], ValidationFinding)
    assert persisted[0].code == "missing_currency"
    assert persisted[0].severity == "warning"
    assert persisted[0].message == "Currency is unclear."
    assert persisted[0].tenant_id == tenant_id
    assert persisted[0].processing_attempt_id == attempt_id


def test_maps_multiple_findings_in_original_order(extraction: InvoiceExtraction) -> None:
    findings = [
        {"code": "missing_invoice_number", "severity": "warning", "message": "First."},
        {"code": "total_not_fully_reconcilable", "severity": "error", "message": "Second."},
    ]

    _, persisted = persist_extraction(uuid4(), uuid4(), uuid4(), extraction, findings)

    assert [(item.code, item.severity, item.message) for item in persisted] == [
        ("missing_invoice_number", "warning", "First."),
        ("total_not_fully_reconcilable", "error", "Second."),
    ]


def test_empty_findings_returns_empty_list(extraction: InvoiceExtraction) -> None:
    _, persisted = persist_extraction(uuid4(), uuid4(), uuid4(), extraction, [])

    assert persisted == []


def test_invoice_header_snapshot_items_and_taxes_are_mapped(extraction: InvoiceExtraction) -> None:
    tenant_id = uuid4()
    document_id = uuid4()

    invoice, _ = persist_extraction(tenant_id, document_id, uuid4(), extraction, [])

    assert invoice.tenant_id == tenant_id
    assert invoice.document_id == document_id
    assert invoice.document_type == "purchase_invoice"
    assert invoice.invoice_number == "INV-1042"
    assert invoice.invoice_date == date(2025, 2, 12)
    assert invoice.due_date is None
    assert invoice.currency == "USD"
    assert invoice.supplier_name == "Northwind Supplies"
    assert invoice.supplier_tax_id == "US-123"
    assert invoice.buyer_name == "Contoso"
    assert invoice.buyer_email is None
    assert invoice.subtotal == Decimal("125.50")
    assert invoice.discount_total is None
    assert invoice.total_amount == Decimal("140.54")
    assert invoice.payment_status == "unknown"
    assert invoice.extraction_snapshot == extraction.model_dump(mode="json", exclude_none=False)

    assert len(invoice.items) == 1
    item = invoice.items[0]
    assert isinstance(item, InvoiceLineItem)
    assert (item.tenant_id, item.line_number, item.description) == (tenant_id, 1, "Paper")
    assert item.quantity == Decimal("2")
    assert item.unit_price == Decimal("62.75")
    assert item.line_total == Decimal("125.50")

    assert len(invoice.taxes) == 1
    tax = invoice.taxes[0]
    assert isinstance(tax, InvoiceTaxDetail)
    assert (tax.tenant_id, tax.line_number, tax.tax_type) == (tenant_id, 1, "Sales tax")
    assert tax.rate == Decimal("0.08")
    assert tax.amount == Decimal("10.04")


def test_missing_required_finding_key_raises_key_error(extraction: InvoiceExtraction) -> None:
    incomplete = {"code": "missing_currency", "severity": "warning"}

    with pytest.raises(KeyError, match="message"):
        persist_extraction(uuid4(), uuid4(), uuid4(), extraction, [incomplete])
