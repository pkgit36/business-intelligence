"""Field-aware evidence verification shared by extraction and evaluation."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


def normalize_text(value: object) -> str:
    if value is None:
        return ""
    return " ".join(str(value).strip().split()).casefold()


def normalize_money(value: object) -> str | None:
    if value is None:
        return None
    try:
        text = str(value).strip()
        text = text.replace(",", "").replace("$", "").replace("€", "").replace("£", "").replace("¥", "")
        return format(Decimal(text), "f")
    except (InvalidOperation, ValueError):
        return None


def normalize_date(value: object) -> str:
    if isinstance(value, date):
        return value.isoformat()
    text = normalize_text(value)
    return text


def resolve_field(invoice: object, field_name: str) -> tuple[bool, object | None]:
    """Resolve a supported scalar or indexed field; (resolved, value)."""
    if not isinstance(invoice, dict):
        if hasattr(invoice, "model_dump"):
            invoice = invoice.model_dump(mode="json", exclude_none=False)
        else:
            return False, None

    scalar = {
        "document_type", "invoice_number", "invoice_date", "due_date", "currency",
        "subtotal", "tax_total", "discount_total", "total_amount", "payment_status",
        "supplier.name", "supplier.tax_id", "supplier.email", "supplier.address",
        "buyer.name", "buyer.tax_id", "buyer.email", "buyer.address",
    }
    if field_name in scalar:
        if "." in field_name:
            party, key = field_name.split(".", 1)
            party_value = invoice.get(party)
            if isinstance(party_value, dict):
                value = party_value.get(key)
                return value is not None, value
            return False, None
        value = invoice.get(field_name)
        return value is not None, value

    match = re.fullmatch(r"(items|tax_details)\.(\d+)\.([A-Za-z_]+)", field_name)
    if not match:
        bracket = re.fullmatch(r"(items|tax_details)\[(\d+)\]\.(\w+)", field_name)
        if bracket:
            match = bracket
        else:
            return False, None
    collection_name, index_text, key = match.groups()
    allowed = {
        "items": {"description", "quantity", "unit_price", "line_total"},
        "tax_details": {"tax_type", "rate", "amount"},
    }
    if key not in allowed[collection_name]:
        return False, None
    try:
        index = int(index_text)
    except ValueError:
        return False, None
    collection = invoice.get(collection_name)
    if not isinstance(collection, list) or index < 0 or index >= len(collection):
        return False, None
    item = collection[index]
    if not isinstance(item, dict):
        return False, None
    value = item.get(key)
    return value is not None, value


def evidence_supports_value(field_name: str, evidence_text: str, value: object) -> bool:
    if value is None:
        return False
    snippet = normalize_text(evidence_text)
    if not snippet:
        return False

    if field_name in {"subtotal", "tax_total", "discount_total", "total_amount", "quantity", "unit_price", "line_total", "rate", "amount"} or field_name.endswith((".quantity", ".unit_price", ".line_total", ".rate", ".amount")):
        expected = normalize_money(value)
        if expected is None:
            return False
        # Evidence snippet must contain a number equal to the extracted value, not merely any number.
        candidates = re.findall(r"-?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)", evidence_text)
        for candidate in candidates:
            if normalize_money(candidate) == expected:
                return True
        return False

    if field_name in {"invoice_date", "due_date"}:
        expected = normalize_date(value)
        if normalize_text(expected) == snippet:
            return True

        try:
            expected_date = date.fromisoformat(expected)
        except ValueError:
            return False

        for candidate_format in (
            "%B %d, %Y", "%b %d, %Y", "%B %d %Y", "%b %d %Y",
            "%m/%d/%Y", "%d/%m/%Y", "%Y-%m-%d", "%m-%d-%Y", "%d-%m-%Y",
        ):
            try:
                parsed = datetime.strptime(evidence_text.strip(), candidate_format).date()
                if parsed == expected_date:
                    return True
            except ValueError:
                pass

        if expected in evidence_text:
            return True
        return False

    return normalize_text(value) == snippet or normalize_text(value) in snippet
