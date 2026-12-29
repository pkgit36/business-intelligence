"""Explicit mapping from canonical Pydantic extraction to relational rows."""

from app.db.models import Invoice, InvoiceLineItem, InvoiceTaxDetail, ValidationFinding
from app.invoice_schema import InvoiceExtraction


def persist_extraction(
    tenant_id,
    document_id,
    attempt_id,
    extraction: InvoiceExtraction,
    findings: list[dict[str, str]],
) -> tuple[Invoice, list[ValidationFinding]]:
    invoice = Invoice(
        tenant_id=tenant_id,
        document_id=document_id,
        document_type=extraction.document_type.value,
        invoice_number=extraction.invoice_number,
        invoice_date=extraction.invoice_date,
        due_date=extraction.due_date,
        currency=extraction.currency,
        supplier_name=extraction.supplier.name,
        buyer_name=extraction.buyer.name,
        supplier_tax_id=extraction.supplier.tax_id,
        buyer_tax_id=extraction.buyer.tax_id,
        supplier_email=extraction.supplier.email,
        buyer_email=extraction.buyer.email,
        supplier_address=extraction.supplier.address,
        buyer_address=extraction.buyer.address,
        subtotal=extraction.subtotal,
        tax_total=extraction.tax_total,
        discount_total=extraction.discount_total,
        shipping_total=extraction.shipping_total,
        total_amount=extraction.total_amount,
        payment_status=extraction.payment_status.value,
        extraction_snapshot=extraction.model_dump(mode="json", exclude_none=False),
    )
    invoice.items = [
        InvoiceLineItem(
            tenant_id=tenant_id,
            line_number=index,
            description=item.description,
            quantity=item.quantity,
            unit_price=item.unit_price,
            line_total=item.line_total,
        )
        for index, item in enumerate(extraction.items, start=1)
    ]
    invoice.taxes = [
        InvoiceTaxDetail(
            tenant_id=tenant_id,
            line_number=index,
            tax_type=tax.tax_type,
            rate=tax.rate,
            amount=tax.amount,
        )
        for index, tax in enumerate(extraction.tax_details, start=1)
    ]
    persisted_findings = [
        ValidationFinding(
            tenant_id=tenant_id,
            processing_attempt_id=attempt_id,
            code=finding["code"],
            severity=finding["severity"],
            message=finding["message"],
        )
        for finding in findings
    ]
    return invoice, persisted_findings
