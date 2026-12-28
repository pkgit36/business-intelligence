from decimal import Decimal
from pathlib import Path

from evaluation.evaluate import (
    decimal_match,
    normalize_text,
    compare_fields,
    sanitize_evaluation_error,
)


def test_decimal_money_comparison_uses_tolerance() -> None:
    assert decimal_match("100.005", "100.00") is True
    assert decimal_match("100.00", "101.00") is False


def test_normalized_text_comparison() -> None:
    assert normalize_text("  Example   Supplier ") == "example supplier"


def test_field_and_line_item_metrics() -> None:
    invoice = {
        "invoice_number": "INV-1",
        "invoice_date": "2024-01-01",
        "supplier": {"name": "Example Supplier"},
        "buyer": {"name": "Example Buyer"},
        "currency": "USD",
        "subtotal": "100.00",
        "tax_total": "10.00",
        "discount_total": "5.00",
        "total_amount": "105.00",
        "items": [{"description": "Chair", "quantity": "1", "unit_price": "100.00", "line_total": "100.00"}],
    }
    truth = {
        "invoice_number": "INV-1",
        "invoice_date": "2024-01-01",
        "supplier": "Example Supplier",
        "buyer": "Example Buyer",
        "currency": "USD",
        "subtotal": "100.00",
        "tax_total": "10.00",
        "discount": "5.00",
        "total_amount": "105.00",
        "items": [{"description": "Chair", "quantity": "1", "unit_price": "100.00", "line_total": "100.00"}],
    }

    metrics, comparisons = compare_fields(invoice, truth)

    assert comparisons["invoice_number"] is True
    assert comparisons["total_amount"] is True
    assert comparisons["line_items.description"] is True
    assert metrics["subtotal"]["conditional_accuracy"] == 1.0
    assert metrics["line_items.quantity"]["conditional_accuracy"] == 1.0


def test_missing_field_abstention_is_not_false_accuracy() -> None:
    invoice = {"currency": None}
    truth = {"currency": None}
    metrics, comparisons = compare_fields(invoice, truth)

    assert "currency" not in comparisons
    assert "currency" not in metrics


def test_evaluation_missing_manifest_returns_nonzero(tmp_path: Path) -> None:
    from evaluation.evaluate import main

    assert main([str(tmp_path / "missing.csv")]) == 1


def test_evaluation_invalid_limit_returns_nonzero(tmp_path: Path) -> None:
    from evaluation.evaluate import main

    manifest = tmp_path / "manifest.csv"
    manifest.write_text("document_id,pdf_path\n", encoding="utf-8")
    assert main([str(manifest), "--limit", "0"]) == 1


def test_sanitised_evaluation_error_preserves_category_without_secret() -> None:
    exc = RuntimeError("401 Authorization: Bearer secret-value; invoice text must remain private")
    result = sanitize_evaluation_error(exc)

    assert result["error_type"] == "RuntimeError"
    assert "secret-value" not in str(result)
    assert "invoice text" not in str(result)


def test_reordered_line_items_match_independently_of_position() -> None:
    invoice = {"items": [{"description": "Table", "quantity": "1", "line_total": "20"}, {"description": "Chair", "quantity": "2", "line_total": "30"}]}
    truth = {"items": [{"description": "Chair", "quantity": "2", "line_total": "30"}, {"description": "Table", "quantity": "1", "line_total": "20"}]}
    metrics, comparisons = compare_fields(invoice, truth)
    assert comparisons["line_items.description"] is True
    assert metrics["line_items"]["matched_items"] == 2
    assert metrics["line_items"]["extra_predicted"] == 0


def test_missing_and_extra_line_items_are_reported() -> None:
    invoice = {"items": [{"description": "Extra"}]}
    truth = {"items": [{"description": "Chair"}]}
    metrics, _ = compare_fields(invoice, truth)
    assert metrics["line_items"]["missing_predicted"] == 1
    assert metrics["line_items"]["extra_predicted"] == 1


def test_empty_metric_population_is_unavailable() -> None:
    metrics, comparisons = compare_fields({}, {"currency": None})
    assert not metrics
    assert not comparisons
