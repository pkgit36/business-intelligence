from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.invoice_schema import InvoiceExtraction


def test_valid_invoice_parses() -> None:
    invoice = InvoiceExtraction.model_validate({
        "document_type": "purchase_invoice",
        "invoice_number": "00123-A",
        "invoice_date": "2024-01-31",
        "currency": "usd",
        "subtotal": "48.71",
        "tax_total": "9.74",
        "discount_total": "48.71",
        "total_amount": "50.10",
        "payment_status": "unpaid",
        "items": [{"description": "Chair", "quantity": "1", "unit_price": "48.71", "line_total": "48.71"}],
        "supplier": {"name": "Example Supplier"},
        "buyer": {"name": "Example Buyer"},
    })

    assert invoice.invoice_number == "00123-A"
    assert invoice.invoice_date == date(2024, 1, 31)
    assert invoice.currency == "USD"
    assert invoice.subtotal == Decimal("48.71")


def test_nullable_fields_and_empty_lists_work() -> None:
    invoice = InvoiceExtraction.model_validate({
        "document_type": "unknown",
        "invoice_number": None,
        "invoice_date": None,
        "due_date": None,
        "currency": None,
        "subtotal": None,
        "tax_total": None,
        "discount_total": None,
        "total_amount": None,
        "payment_status": "unknown",
        "items": [],
        "tax_details": [],
        "supplier": {},
        "buyer": {},
        "evidence": [],
        "missing_or_ambiguous_fields": [],
    })

    assert invoice.items == []
    assert invoice.supplier.name is None


def test_invalid_enum_is_rejected() -> None:
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate({"document_type": "invoice", "payment_status": "unknown"})


def test_invalid_date_is_rejected() -> None:
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate({"invoice_date": "not-a-date"})


def test_extra_fields_are_rejected() -> None:
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate({"unexpected": True})


def test_decimal_values_are_preserved() -> None:
    invoice = InvoiceExtraction.model_validate({"subtotal": "123.450", "tax_total": 10.25})
    assert isinstance(invoice.subtotal, Decimal)
    assert invoice.subtotal == Decimal("123.450")


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_decimal_values_are_rejected(value: str) -> None:
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate({"subtotal": value})


def test_legitimate_negative_credit_note_values_remain_supported() -> None:
    invoice = InvoiceExtraction.model_validate({"document_type": "credit_note", "subtotal": "-48.71", "items": [{"quantity": "-1", "unit_price": "48.71", "line_total": "-48.71"}]})
    assert invoice.subtotal == Decimal("-48.71")


@pytest.mark.parametrize("code", ["USD", "eur", "GBP", "inr"])
def test_valid_iso_currency_codes_are_accepted(code: str) -> None:
    invoice = InvoiceExtraction.model_validate({"currency": code})
    assert invoice.currency == code.upper()


@pytest.mark.parametrize("code", ["ABC", "XYZ", "ZZZ"])
def test_invalid_three_letter_currency_codes_are_rejected(code: str) -> None:
    with pytest.raises(ValidationError):
        InvoiceExtraction.model_validate({"currency": code})


def test_null_currency_remains_valid() -> None:
    assert InvoiceExtraction.model_validate({"currency": None}).currency is None


def test_shipping_total_is_preserved() -> None:
    invoice = InvoiceExtraction.model_validate({"shipping_total": "11.13"})
    assert invoice.shipping_total == Decimal("11.13")
