from decimal import Decimal
from pathlib import Path

import pytest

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

    assert comparisons["currency"] is True
    assert metrics["currency"]["correct_absences"] == 1
    assert metrics["currency"]["attempted"] == 0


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
    metrics, comparisons = compare_fields({}, {})
    assert not metrics
    assert not comparisons


def test_explicit_null_and_missing_ground_truth_keys_are_distinct() -> None:
    metrics, comparisons = compare_fields({"currency": None}, {"currency": None})
    assert comparisons["currency"] is True
    assert metrics["currency"]["correct_absences"] == 1
    assert metrics["currency"]["attempted"] == 0

    metrics, comparisons = compare_fields({"currency": "USD"}, {"currency": None})
    assert comparisons["currency"] is False
    assert metrics["currency"]["incorrect"] == 1

    metrics, comparisons = compare_fields({"currency": "USD"}, {})
    assert not metrics
    assert not comparisons


def test_matched_item_incorrect_quantity_is_not_fully_correct() -> None:
    invoice = {"items": [{"description": "Chair", "quantity": "2", "unit_price": "10", "line_total": "20"}]}
    truth = {"items": [{"description": "Chair", "quantity": "1", "unit_price": "10", "line_total": "10"}]}
    metrics, comparisons = compare_fields(invoice, truth)
    assert comparisons["line_items.quantity"] is False
    assert metrics["line_items.quantity"]["incorrect"] == 1


def test_missing_line_field_counts_as_abstention() -> None:
    invoice = {"items": []}
    truth = {"items": [{"description": "Chair", "quantity": "1"}]}
    metrics, _ = compare_fields(invoice, truth)
    assert metrics["line_items.description"]["abstentions"] == 1
    assert metrics["line_items.quantity"]["abstentions"] == 1


def test_duplicate_descriptions_match_by_available_amounts() -> None:
    invoice = {"items": [{"description": "Chair", "quantity": "1", "unit_price": "20", "line_total": "20"}, {"description": "Chair", "quantity": "1", "unit_price": "10", "line_total": "10"}]}
    truth = {"items": [{"description": "Chair", "quantity": "1", "unit_price": "10", "line_total": "10"}, {"description": "Chair", "quantity": "1", "unit_price": "20", "line_total": "20"}]}
    metrics, _ = compare_fields(invoice, truth)
    assert metrics["line_items"]["missing_predicted"] == 0
    assert metrics["line_items"]["extra_predicted"] == 0


def test_load_existing_successful_invoice_participates_without_api(tmp_path: Path) -> None:
    from evaluation.evaluate import load_existing_successful_invoice
    result_path = tmp_path / "ok.json"
    result_path.write_text('{"processing_status":"needs_review","invoice":{"supplier":{"name":"Supplier"},"invoice_number":"INV-1","document_type":"unknown","payment_status":"unknown","items":[],"tax_details":[],"evidence":[],"missing_or_ambiguous_fields":[]}}', encoding="utf-8")
    loaded = load_existing_successful_invoice("ok", result_path)
    assert loaded is not None
    assert loaded[0] == "ok"


def test_load_existing_failed_or_malformed_result_is_excluded(tmp_path: Path) -> None:
    from evaluation.evaluate import load_existing_successful_invoice
    failed = tmp_path / "failed.json"
    failed.write_text('{"processing_status":"failed","invoice":{}}', encoding="utf-8")
    malformed = tmp_path / "malformed.json"
    malformed.write_text("{not-json", encoding="utf-8")
    assert load_existing_successful_invoice("failed", failed) is None
    assert load_existing_successful_invoice("malformed", malformed) is None


def test_valid_completed_skip_is_not_reprocessed(monkeypatch, tmp_path: Path) -> None:
    from evaluation import evaluate

    pdf = tmp_path / "invoice.pdf"
    pdf.write_text("pdf placeholder", encoding="utf-8")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(f"document_id,pdf_path\nok,{pdf}\n", encoding="utf-8")
    output_dir = tmp_path / "results"
    output_dir.mkdir()
    (output_dir / "ok.json").write_text('{"processing_status":"completed","invoice":{"invoice_number":"INV-1","document_type":"unknown","payment_status":"unknown","items":[],"tax_details":[],"evidence":[],"missing_or_ambiguous_fields":[]}}', encoding="utf-8")

    called = False
    def unexpected_process(_pdf):
        nonlocal called
        called = True
        raise AssertionError("process_invoice must not be called")
    monkeypatch.setattr(evaluate, "process_invoice", unexpected_process)

    assert evaluate.main([str(manifest), "--api-call", "--skip-completed", "--output-dir", str(output_dir)]) == 0
    assert called is False


@pytest.mark.parametrize("existing", [
    '{"processing_status":"completed"}',
    '{"processing_status":"completed","invoice":null}',
    '{"processing_status":"completed","invoice":{"document_type":"invalid"}}',
    '{"processing_status":"needs_review","invoice":{"document_type":"invalid"}}',
    '{not-json',
])
def test_malformed_or_invalid_existing_result_is_reprocessed(monkeypatch, tmp_path: Path, existing: str) -> None:
    from evaluation import evaluate

    pdf = tmp_path / "invoice.pdf"
    pdf.write_text("pdf placeholder", encoding="utf-8")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(f"document_id,pdf_path\nretry,{pdf}\n", encoding="utf-8")
    output_dir = tmp_path / "results"
    output_dir.mkdir()
    (output_dir / "retry.json").write_text(existing, encoding="utf-8")

    calls = 0
    def successful_process(_pdf):
        nonlocal calls
        calls += 1
        return {"processing_status":"completed","invoice":{"invoice_number":"INV-2","document_type":"unknown","payment_status":"unknown","items":[],"tax_details":[],"evidence":[],"missing_or_ambiguous_fields":[]}}
    monkeypatch.setattr(evaluate, "process_invoice", successful_process)

    assert evaluate.main([str(manifest), "--api-call", "--skip-completed", "--output-dir", str(output_dir)]) == 0
    assert calls == 1


def test_aggregate_preserves_correct_absences(monkeypatch, tmp_path: Path) -> None:
    from evaluation import evaluate
    import json

    pdf = tmp_path / "invoice.pdf"
    pdf.write_text("pdf placeholder", encoding="utf-8")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(f"document_id,pdf_path\nok,{pdf}\n", encoding="utf-8")
    truth = tmp_path / "truth.jsonl"
    truth.write_text(json.dumps({"document_id":"ok","currency":None}) + "\n", encoding="utf-8")
    output_dir = tmp_path / "results"

    def successful_process(_pdf):
        return {"processing_status":"completed","invoice":{"currency":None,"document_type":"unknown","payment_status":"unknown","items":[],"tax_details":[],"evidence":[],"missing_or_ambiguous_fields":[]}}
    monkeypatch.setattr(evaluate, "process_invoice", successful_process)

    assert evaluate.main([str(manifest), "--api-call", "--ground-truth", str(truth), "--output-dir", str(output_dir)]) == 0
    summary = json.loads((output_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["successfully_evaluated_count"] == 1
    assert summary["field_metrics"]["currency"]["correct_absences"] == 1
    assert summary["field_metrics"]["currency"]["attempted"] == 0


def test_successfully_evaluated_requires_applicable_comparison(monkeypatch, tmp_path: Path) -> None:
    from evaluation import evaluate
    import json

    pdf = tmp_path / "invoice.pdf"
    pdf.write_text("pdf placeholder", encoding="utf-8")
    manifest = tmp_path / "manifest.csv"
    manifest.write_text(f"document_id,pdf_path\nok,{pdf}\n", encoding="utf-8")
    truth = tmp_path / "truth.jsonl"
    truth.write_text(json.dumps({"document_id":"ok","items":[]}) + "\n", encoding="utf-8")
    output_dir = tmp_path / "results"

    def successful_process(_pdf):
        return {"processing_status":"completed","invoice":{"document_type":"unknown","payment_status":"unknown","items":[],"tax_details":[],"evidence":[],"missing_or_ambiguous_fields":[]}}
    monkeypatch.setattr(evaluate, "process_invoice", successful_process)

    assert evaluate.main([str(manifest), "--api-call", "--ground-truth", str(truth), "--output-dir", str(output_dir)]) == 0
    summary = json.loads((output_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["successfully_evaluated_count"] == 0
