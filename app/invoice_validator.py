"""Financial and business validation for extracted invoices."""

from __future__ import annotations

from decimal import Decimal
from typing import Iterable, Literal

from pydantic import BaseModel, ConfigDict

from app.invoice_schema import DocumentType, InvoiceExtraction


class ValidationFinding(BaseModel):
    """One deterministic validation finding."""

    model_config = ConfigDict(extra="forbid")

    code: str
    severity: Literal["error", "warning"]
    message: str


def validate_invoice(
    invoice: InvoiceExtraction,
    tolerance: Decimal = Decimal("0.01"),
) -> list[ValidationFinding]:
    """Validate an invoice without discarding or modifying extracted values."""

    findings: list[ValidationFinding] = []
    tolerance = abs(tolerance)

    for item in invoice.items:
        if item.quantity is not None and item.unit_price is not None and item.line_total is not None:
            expected_line_total = item.quantity * item.unit_price
            if abs(expected_line_total - item.line_total) > tolerance:
                findings.append(ValidationFinding(
                    code="line_quantity_price_mismatch",
                    severity="warning",
                    message="Quantity multiplied by unit price does not match the line total.",
                ))

    line_totals = [item.line_total for item in invoice.items if item.line_total is not None]
    if invoice.items and len(line_totals) == len(invoice.items) and invoice.subtotal is not None:
        actual = sum(line_totals, Decimal("0"))
        if abs(actual - invoice.subtotal) > tolerance:
            findings.append(ValidationFinding(
                code="line_total_mismatch",
                severity="error",
                message="Sum of line item totals does not match subtotal.",
            ))

    tax_amounts = [tax.amount for tax in invoice.tax_details if tax.amount is not None]
    if invoice.tax_details and len(tax_amounts) == len(invoice.tax_details) and invoice.tax_total is not None:
        actual = sum(tax_amounts, Decimal("0"))
        if abs(actual - invoice.tax_total) > tolerance:
            findings.append(ValidationFinding(
                code="tax_total_mismatch",
                severity="error",
                message="Sum of tax component amounts does not match tax total.",
            ))

    if all(value is not None for value in (
        invoice.subtotal,
        invoice.tax_total,
        invoice.total_amount,
    )):
        discount = invoice.discount_total or Decimal("0")
        shipping = invoice.shipping_total or Decimal("0")
        expected = invoice.subtotal + invoice.tax_total - discount + shipping
        difference = abs(expected - invoice.total_amount)
        if difference > tolerance:
            code = "rounding_difference" if difference <= tolerance * Decimal("2") else "total_not_fully_reconcilable"
            message = (
                "The total differs within a small rounding or tolerance range."
                if code == "rounding_difference"
                else "Total does not reconcile with the modelled subtotal, tax, and discount; freight, fees, credits, withholding, rounding, or other adjustments may apply."
            )
            findings.append(ValidationFinding(code=code, severity="warning", message=message))

    is_credit = invoice.document_type == DocumentType.credit_note
    monetary_values = (
        invoice.subtotal,
        invoice.tax_total,
        invoice.discount_total,
        invoice.shipping_total,
        invoice.total_amount,
    )
    if not is_credit:
        for value in monetary_values:
            if value is not None and value < 0:
                findings.append(ValidationFinding(
                    code="negative_amount",
                    severity="warning",
                    message="A negative monetary amount was found on a non-credit document.",
                ))
                break

    for item in invoice.items:
        if not is_credit:
            values = (item.quantity, item.unit_price, item.line_total)
            if any(value is not None and value < 0 for value in values):
                findings.append(ValidationFinding(
                    code="negative_line_value",
                    severity="warning",
                    message="A negative line-item quantity or amount was found on a non-credit document.",
                ))
                break

    if invoice.discount_total is not None and invoice.discount_total < 0 and not is_credit:
        findings.append(ValidationFinding(
            code="negative_discount",
            severity="warning",
            message="A negative discount was found on a non-credit document.",
        ))

    if invoice.invoice_date and invoice.due_date and invoice.due_date < invoice.invoice_date:
        findings.append(ValidationFinding(
            code="due_before_invoice",
            severity="warning",
            message="Due date is earlier than invoice date.",
        ))

    if not invoice.invoice_number:
        findings.append(ValidationFinding(
            code="missing_invoice_number",
            severity="warning",
            message="Invoice number is missing or not identifiable.",
        ))
    if not invoice.invoice_date:
        findings.append(ValidationFinding(
            code="missing_invoice_date",
            severity="warning",
            message="Invoice date is missing or ambiguous.",
        ))
    if not invoice.currency:
        has_currency_ambiguity = "currency" in invoice.missing_or_ambiguous_fields
        message = (
            "Currency is missing or ambiguous; a visible symbol such as '$' is not sufficient to identify an ISO currency code."
            if has_currency_ambiguity
            else "Currency is missing or not identifiable."
        )
        findings.append(ValidationFinding(
            code="missing_currency",
            severity="warning",
            message=message,
        ))

    if not invoice.supplier.name or not invoice.supplier.name.strip():
        findings.append(ValidationFinding(
            code="missing_supplier_name",
            severity="warning",
            message="Supplier name is missing or not identifiable.",
        ))
    if not invoice.buyer.name or not invoice.buyer.name.strip():
        findings.append(ValidationFinding(
            code="missing_buyer_name",
            severity="warning",
            message="Buyer name is missing or not identifiable.",
        ))

    for ambiguity in invoice.missing_or_ambiguous_fields:
        if ambiguity.startswith("missing_evidence:"):
            field_name = ambiguity.removeprefix("missing_evidence:")
            findings.append(ValidationFinding(
                code="missing_field_evidence",
                severity="warning",
                message=f"Extracted field '{field_name}' is missing supporting evidence.",
            ))

    return findings


def find_duplicate_invoice_numbers(invoices: Iterable[tuple[str, InvoiceExtraction]]) -> list[dict[str, object]]:
    """Return document IDs sharing a normalized non-empty invoice number."""

    grouped: dict[str, list[str]] = {}
    for document_id, invoice in invoices:
        if invoice.invoice_number:
            normalized = " ".join(invoice.invoice_number.split()).casefold()
            grouped.setdefault(normalized, []).append(document_id)

    duplicates: list[dict[str, object]] = []
    for invoice_number, document_ids in grouped.items():
        unique_ids = sorted(set(document_ids))
        if len(unique_ids) > 1:
            duplicates.append({
                "invoice_number": invoice_number,
                "document_ids": unique_ids,
                "count": len(unique_ids),
            })
    return duplicates
