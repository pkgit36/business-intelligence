"""Financial and business validation for extracted invoices."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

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
        expected = invoice.subtotal + invoice.tax_total - discount
        if abs(expected - invoice.total_amount) > tolerance:
            findings.append(ValidationFinding(
                code="total_not_fully_reconcilable",
                severity="warning",
                message="Total does not reconcile with the modelled subtotal, tax, and discount; other adjustments may apply.",
            ))

    is_credit = invoice.document_type == DocumentType.credit_note
    monetary_values = (
        invoice.subtotal,
        invoice.tax_total,
        invoice.discount_total,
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
        findings.append(ValidationFinding(
            code="missing_currency",
            severity="warning",
            message="Currency is missing or ambiguous.",
        ))

    return findings
