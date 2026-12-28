"""Strict canonical Pydantic models for invoice extraction."""

from __future__ import annotations

from decimal import Decimal
from enum import Enum
from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator

ISO_4217_CODES = frozenset({
    "AED", "AFN", "ALL", "AMD", "ANG", "AOA", "ARS", "AUD", "AWG", "AZN",
    "BAM", "BBD", "BDT", "BGN", "BHD", "BIF", "BMD", "BND", "BOB", "BOV", "BRL", "BSD", "BTN", "BWP", "BYN", "BZD",
    "CAD", "CDF", "CHE", "CHF", "CHW", "CLF", "CLP", "CNY", "COP", "COU", "CRC", "CUP", "CVE", "CZK",
    "DJF", "DKK", "DOP", "DZD", "EGP", "ERN", "ETB", "EUR",
    "FJD", "FKP", "GBP", "GEL", "GHS", "GIP", "GMD", "GNF", "GTQ", "GYD",
    "HKD", "HNL", "HTG", "HUF", "IDR", "ILS", "INR", "IQD", "IRR", "ISK",
    "JMD", "JOD", "JPY", "KES", "KGS", "KHR", "KMF", "KPW", "KRW", "KWD", "KYD", "KZT",
    "LAK", "LBP", "LKR", "LRD", "LSL", "LYD", "MAD", "MDL", "MGA", "MKD", "MMK", "MNT", "MOP", "MRU", "MUR", "MVR", "MWK", "MXN", "MXV", "MYR", "MZN",
    "NAD", "NGN", "NIO", "NOK", "NPR", "NZD", "OMR", "PAB", "PEN", "PGK", "PHP", "PKR", "PLN", "PYG", "QAR", "RON", "RSD", "RUB", "RWF",
    "SAR", "SBD", "SCR", "SDG", "SEK", "SGD", "SHP", "SLE", "SOS", "SRD", "SSP", "STN", "SVC", "SYP", "SZL",
    "THB", "TJS", "TMT", "TND", "TOP", "TRY", "TTD", "TWD", "TZS", "UAH", "UGX", "USD", "USN", "UYI", "UYU", "UYW", "UZS",
    "VED", "VES", "VND", "VUV", "WST", "XAF", "XAG", "XAU", "XBA", "XBB", "XBC", "XBD", "XCD", "XDR", "XOF", "XPD", "XPF", "XPT", "XSU", "XTS", "XUA",
    "YER", "ZAR", "ZMW", "ZWG",
})


class StrictModel(BaseModel):
    """Base model that forbids fields not defined by the canonical schema."""

    model_config = ConfigDict(extra="forbid")


class DocumentType(str, Enum):
    purchase_invoice = "purchase_invoice"
    sales_invoice = "sales_invoice"
    credit_note = "credit_note"
    unknown = "unknown"


class PaymentStatus(str, Enum):
    paid = "paid"
    unpaid = "unpaid"
    partially_paid = "partially_paid"
    unknown = "unknown"


class Party(StrictModel):
    name: str | None = None
    tax_id: str | None = None
    email: str | None = None
    address: str | None = None


def finite_decimal(value: Decimal | None) -> Decimal | None:
    if value is not None and not value.is_finite():
        raise ValueError("Decimal value must be finite")
    return value


class LineItem(StrictModel):
    description: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    line_total: Decimal | None = None

    @field_validator("quantity", "unit_price", "line_total")
    @classmethod
    def quantities_must_be_finite(cls, value: Decimal | None) -> Decimal | None:
        return finite_decimal(value)


class TaxDetail(StrictModel):
    tax_type: str
    rate: Decimal | None = None
    amount: Decimal | None = None

    @field_validator("rate", "amount")
    @classmethod
    def tax_values_must_be_finite(cls, value: Decimal | None) -> Decimal | None:
        return finite_decimal(value)


class Evidence(StrictModel):
    field_name: str
    page_number: int = Field(ge=1)
    source_text: str

    @field_validator("source_text")
    @classmethod
    def source_text_must_be_short(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("source_text must not be blank")
        return value.strip()[:500]


class InvoiceExtraction(StrictModel):
    document_type: DocumentType = DocumentType.unknown
    invoice_number: str | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    currency: str | None = None
    subtotal: Decimal | None = None
    tax_total: Decimal | None = None
    discount_total: Decimal | None = None
    shipping_total: Decimal | None = None
    total_amount: Decimal | None = None
    payment_status: PaymentStatus = PaymentStatus.unknown
    items: list[LineItem] = Field(default_factory=list)
    tax_details: list[TaxDetail] = Field(default_factory=list)
    supplier: Party = Field(default_factory=Party)
    buyer: Party = Field(default_factory=Party)
    evidence: list[Evidence] = Field(default_factory=list)
    missing_or_ambiguous_fields: list[str] = Field(default_factory=list)

    @field_validator("currency")
    @classmethod
    def validate_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip().upper()
        if len(value) != 3 or not value.isalpha():
            raise ValueError("currency must be a 3-letter ISO 4217 code")
        if value not in ISO_4217_CODES:
            raise ValueError("currency must be a valid ISO 4217 code")
        return value

    @field_validator("subtotal", "tax_total", "discount_total", "shipping_total", "total_amount")
    @classmethod
    def monetary_values_must_be_finite(cls, value: Decimal | None) -> Decimal | None:
        return finite_decimal(value)

    @field_validator("invoice_number")
    @classmethod
    def preserve_invoice_number(cls, value: str | None) -> str | None:
        if value is not None:
            value = value.strip()
            return value or None
        return None
