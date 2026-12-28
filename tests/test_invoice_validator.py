from decimal import Decimal
from datetime import date

from app.invoice_schema import DocumentType, InvoiceExtraction, LineItem, TaxDetail
from app.invoice_validator import validate_invoice


def findings_for(invoice: InvoiceExtraction) -> dict[str, str]:
    return {finding.code: finding.severity for finding in validate_invoice(invoice)}


def test_consistent_invoice_has_no_reconciliation_errors() -> None:
    invoice = InvoiceExtraction.model_validate({
        "document_type": "purchase_invoice",
        "invoice_number": "INV-1",
        "invoice_date": "2024-01-01",
        "currency": "USD",
        "subtotal": "100.00",
        "tax_total": "10.00",
        "discount_total": "5.00",
        "total_amount": "105.00",
        "items": [{"line_total": "100.00"}],
        "tax_details": [{"tax_type": "VAT", "amount": "10.00"}],
    })

    findings = findings_for(invoice)
    assert "line_total_mismatch" not in findings
    assert "tax_total_mismatch" not in findings
    assert "total_not_fully_reconcilable" not in findings


def test_line_item_subtotal_mismatch_is_flagged() -> None:
    invoice = InvoiceExtraction.model_validate({
        "subtotal": "100.00", "items": [{"line_total": "90.00"}],
        "invoice_number": "1", "invoice_date": "2024-01-01", "currency": "USD",
    })
    assert "line_total_mismatch" in findings_for(invoice)


def test_tax_total_mismatch_is_flagged() -> None:
    invoice = InvoiceExtraction.model_validate({
        "tax_total": "20.00", "tax_details": [{"tax_type": "VAT", "amount": "10.00"}],
        "invoice_number": "1", "invoice_date": "2024-01-01", "currency": "USD",
    })
    assert "tax_total_mismatch" in findings_for(invoice)


def test_missing_optional_values_do_not_false_fail() -> None:
    invoice = InvoiceExtraction.model_validate({"invoice_number": "1", "invoice_date": "2024-01-01", "currency": "USD"})
    findings = findings_for(invoice)
    assert "line_total_mismatch" not in findings
    assert "tax_total_mismatch" not in findings
    assert "total_not_fully_reconcilable" not in findings


def test_date_warning_is_structured() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "1", "invoice_date": "2024-05-10", "due_date": "2024-05-01", "currency": "USD",
    })
    assert findings_for(invoice).get("due_before_invoice") == "warning"


def test_decimal_tolerance_is_used() -> None:
    invoice = InvoiceExtraction.model_validate({
        "subtotal": "100.00", "items": [{"line_total": "100.005"}],
        "invoice_number": "1", "invoice_date": "2024-01-01", "currency": "USD",
    })
    findings = validate_invoice(invoice, tolerance=Decimal("0.01"))
    assert not any(f.code == "line_total_mismatch" for f in findings)


def test_credit_note_allows_negative_amounts() -> None:
    invoice = InvoiceExtraction.model_validate({
        "document_type": "credit_note",
        "invoice_number": "CN-1",
        "invoice_date": "2024-01-01",
        "currency": "USD",
        "total_amount": "-50.00",
    })
    assert "negative_amount" not in findings_for(invoice)


def test_total_mismatch_has_unreconciled_warning_not_error() -> None:
    invoice = InvoiceExtraction.model_validate({
        "subtotal": "100.00", "tax_total": "10.00", "discount_total": "0.00", "total_amount": "125.00",
        "invoice_number": "1", "invoice_date": "2024-01-01", "currency": "USD",
    })
    findings = findings_for(invoice)
    assert findings["total_not_fully_reconcilable"] == "warning"
