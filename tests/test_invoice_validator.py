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


def test_quantity_times_unit_price_mismatch_is_warning() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "1", "invoice_date": "2024-01-01", "currency": "USD",
        "items": [{"quantity": "2", "unit_price": "10.00", "line_total": "25.00"}],
    })
    assert findings_for(invoice).get("line_quantity_price_mismatch") == "warning"


def test_fractional_quantity_times_unit_price_is_supported() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "1", "invoice_date": "2024-01-01", "currency": "USD",
        "items": [{"quantity": "1.5", "unit_price": "10.00", "line_total": "15.00"}],
    })
    assert "line_quantity_price_mismatch" not in findings_for(invoice)


def test_multiple_taxes_are_summed() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "1", "invoice_date": "2024-01-01", "currency": "USD",
        "tax_total": "15.00",
        "tax_details": [{"tax_type": "GST", "amount": "10.00"}, {"tax_type": "VAT", "amount": "5.00"}],
    })
    assert "tax_total_mismatch" not in findings_for(invoice)


def test_discount_and_freight_reconciliation_preserve_warning_only() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "1", "invoice_date": "2024-01-01", "currency": "USD",
        "subtotal": "100.00", "tax_total": "10.00", "discount_total": "5.00", "total_amount": "115.00",
    })
    assert findings_for(invoice).get("total_not_fully_reconcilable") == "warning"


def test_small_rounding_difference_is_classified_separately() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "1", "invoice_date": "2024-01-01", "currency": "USD",
        "subtotal": "100.00", "tax_total": "10.00", "discount_total": "5.00", "total_amount": "105.02",
    })
    assert findings_for(invoice).get("rounding_difference") == "warning"


def test_negative_line_value_warning_is_not_failure() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "1", "invoice_date": "2024-01-01", "currency": "USD",
        "items": [{"quantity": "1", "unit_price": "-10.00", "line_total": "-10.00"}],
    })
    assert findings_for(invoice).get("negative_line_value") == "warning"


def test_duplicate_invoice_numbers_are_reported_at_dataset_level() -> None:
    from app.invoice_validator import find_duplicate_invoice_numbers

    first = InvoiceExtraction.model_validate({"invoice_number": " INV-001 "})
    second = InvoiceExtraction.model_validate({"invoice_number": "inv-001"})
    duplicates = find_duplicate_invoice_numbers([("a.pdf", first), ("b.pdf", second)])
    assert duplicates == [{"invoice_number": "inv-001", "document_ids": ["a.pdf", "b.pdf"], "count": 2}]


def test_missing_supplier_and_buyer_names_are_flagged() -> None:
    invoice = InvoiceExtraction.model_validate({
        "supplier": {},
        "buyer": {},
        "invoice_number": "1",
        "invoice_date": "2024-01-01",
        "currency": "USD",
    })
    findings = findings_for(invoice)
    assert findings.get("missing_supplier_name") == "warning"
    assert findings.get("missing_buyer_name") == "warning"


def test_missing_evidence_labels_create_review_findings() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "1",
        "invoice_date": "2024-01-01",
        "currency": "USD",
        "supplier": {"name": "Example Supplier"},
        "buyer": {"name": "Example Buyer"},
        "missing_or_ambiguous_fields": [
            "missing_evidence:supplier.name",
            "missing_evidence:buyer.name",
        ],
    })

    findings = validate_invoice(invoice)
    evidence_findings = [finding for finding in findings if finding.code == "missing_field_evidence"]
    assert len(evidence_findings) == 2


def test_shipping_reconciles_with_subtotal_discount_and_total() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "1", "invoice_date": "2012-03-06", "currency": "USD",
        "subtotal": "48.71", "tax_total": "0", "discount_total": "9.74",
        "shipping_total": "11.13", "total_amount": "50.10",
    })
    findings = findings_for(invoice)
    assert "total_not_fully_reconcilable" not in findings
