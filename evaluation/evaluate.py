"""Controlled invoice evaluation with an explicit opt-in API-call flag."""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from decimal import Decimal
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.ai_main import process_invoice


def load_ground_truth(path: str | None) -> dict[str, dict]:
    if not path:
        return {}
    truth_path = Path(path)
    if not truth_path.exists():
        raise FileNotFoundError(f"Ground truth file does not exist: {truth_path}")
    if truth_path.suffix.lower() == ".csv":
        with truth_path.open("r", encoding="utf-8", newline="") as handle:
            return {row["document_id"]: dict(row) for row in csv.DictReader(handle)}

    records: dict[str, dict] = {}
    with truth_path.open("r", encoding="utf-8") as handle:
        if truth_path.suffix.lower() == ".jsonl":
            for line in handle:
                if line.strip():
                    item = json.loads(line)
                    records[str(item["document_id"])] = item
        else:
            data = json.loads(handle.read())
            for item in data if isinstance(data, list) else data.values():
                records[str(item["document_id"])] = item
    return records


def normalize_text(value: object) -> str:
    if value is None:
        return ""
    return " ".join(str(value).strip().split()).casefold()


def decimal_match(actual: object, expected: object, tolerance: Decimal = Decimal("0.01")) -> bool:
    if actual in (None, "") or expected in (None, ""):
        return actual in (None, "") and expected in (None, "")
    try:
        return abs(Decimal(str(actual)) - Decimal(str(expected))) <= abs(tolerance)
    except Exception:
        return False


def scalar_match(field: str, actual: object, expected: object) -> bool:
    if field in {"subtotal", "tax_total", "discount", "discount_total", "total_amount", "quantity", "unit_price", "line_total"}:
        return decimal_match(actual, expected)
    return normalize_text(actual) == normalize_text(expected)


def parse_ground_truth_value(value: object) -> object:
    if not isinstance(value, str):
        return value
    text = value.strip()
    if not text:
        return None
    if text.startswith("[") or text.startswith("{"):
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass
    return value


def compare_fields(invoice: dict, truth: dict) -> tuple[dict[str, dict], dict[str, bool]]:
    field_map = {
        "invoice_number": "invoice_number",
        "invoice_date": "invoice_date",
        "supplier": "supplier",
        "buyer": "buyer",
        "currency": "currency",
        "subtotal": "subtotal",
        "tax_total": "tax_total",
        "discount": "discount_total",
        "total_amount": "total_amount",
    }
    metrics: dict[str, dict] = {}
    comparisons: dict[str, bool] = {}

    for field, invoice_key in field_map.items():
        if field not in truth:
            continue
        expected = parse_ground_truth_value(truth[field])
        actual = invoice.get(invoice_key)
        if field in {"supplier", "buyer"}:
            actual_value = actual.get("name") if isinstance(actual, dict) else actual
            expected_value = expected.get("name") if isinstance(expected, dict) else expected
        else:
            actual_value = actual
            expected_value = expected
        matched = scalar_match(field, actual_value, expected_value)
        comparisons[field] = matched
        metrics.setdefault(field, {"compared": 0, "matched": 0, "abstentions": 0})
        metrics[field]["compared"] += 1
        metrics[field]["matched"] += int(matched)
        if expected_value in (None, "") and actual_value in (None, ""):
            metrics[field]["abstentions"] += 1

    line_truth = parse_ground_truth_value(truth.get("line_items", truth.get("items")))
    if isinstance(line_truth, list):
        actual_items = invoice.get("items") if isinstance(invoice.get("items"), list) else []
        for index, expected_item in enumerate(line_truth):
            actual_item = actual_items[index] if index < len(actual_items) else {}
            if not isinstance(expected_item, dict):
                continue
            for line_field in ("description", "quantity", "unit_price", "line_total"):
                if line_field not in expected_item:
                    continue
                field_name = f"line_items.{line_field}"
                matched = scalar_match(line_field, actual_item.get(line_field), expected_item[line_field])
                comparisons[field_name] = matched
                metrics.setdefault(field_name, {"compared": 0, "matched": 0, "abstentions": 0})
                metrics[field_name]["compared"] += 1
                metrics[field_name]["matched"] += int(matched)
                if expected_item[line_field] in (None, "") and actual_item.get(line_field) in (None, ""):
                    metrics[field_name]["abstentions"] += 1

    for metric in metrics.values():
        compared = metric["compared"]
        metric["accuracy"] = round(metric["matched"] / compared, 6) if compared else None
        metric["abstention_accuracy"] = round(metric["abstentions"] / compared, 6) if compared else None
    return metrics, comparisons


def verify_evidence(invoice: dict, pdf_path: Path) -> dict:
    evidence = invoice.get("evidence") if isinstance(invoice.get("evidence"), list) else []
    if not evidence:
        return {"supported": 0, "verified": 0, "support_rate": None}
    try:
        from app.pdf_reader import extract_pdf_text
        extracted = extract_pdf_text(pdf_path)
        page_text = {page["page_number"]: normalize_text(page["text"]) for page in extracted["pages"]}
    except Exception:
        return {"supported": 0, "verified": 0, "support_rate": None}

    total = len([item for item in evidence if isinstance(item, dict)])
    verified = sum(
        1 for item in evidence
        if isinstance(item, dict)
        and normalize_text(item.get("source_text"))
        and normalize_text(item.get("source_text")) in page_text.get(item.get("page_number"), "")
    )
    return {"supported": total, "verified": verified, "support_rate": round(verified / total, 6) if total else None}


def sanitize_evaluation_error(exc: Exception) -> dict:
    import re

    message = re.sub(
        r"(?i)authorization\s*:\s*bearer\s+[A-Za-z0-9._~-]+",
        "Authorization: Bearer <redacted>",
        str(exc),
    )
    message = re.sub(
        r"(?i)(api[_ -]?key|authorization|bearer|token)\s*[:=]?\s*[A-Za-z0-9._~-]+",
        r"\1=<redacted>",
        message,
    )
    message = re.sub(r"(?i);?\s*invoice text.*$", "", message)
    message = " ".join(message.split())[:500]
    return {
        "error_type": exc.__class__.__name__,
        "error_category": "processing_failure",
        "error_message": message,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run controlled invoice extraction evaluation.")
    parser.add_argument("manifest", help="CSV with document_id and pdf_path columns")
    parser.add_argument("--output-dir", default="evaluation/results")
    parser.add_argument("--ground-truth", help="Optional CSV or JSON/JSONL ground truth")
    parser.add_argument("--limit", type=int, default=3, help="Maximum documents in this run")
    parser.add_argument("--api-call", action="store_true", help="Required to make Gemini API calls")
    parser.add_argument("--skip-completed", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.limit < 1:
        print("Evaluation could not run: --limit must be at least 1", file=sys.stderr)
        return 1
    manifest = Path(args.manifest)
    if not manifest.exists():
        print(f"Evaluation could not run: manifest does not exist: {manifest}", file=sys.stderr)
        return 1
    output_dir = Path(args.output_dir)
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        with manifest.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
    except (OSError, csv.Error) as exc:
        print(f"Evaluation could not run: {exc.__class__.__name__}: {exc}", file=sys.stderr)
        return 1

    try:
        ground_truth = load_ground_truth(args.ground_truth)
    except (FileNotFoundError, json.JSONDecodeError, csv.Error) as exc:
        print(f"Evaluation could not run: ground truth invalid: {exc.__class__.__name__}", file=sys.stderr)
        return 1

    selected = rows[: args.limit]
    results: list[dict] = []
    completed_count = 0
    failed_count = 0
    skipped_count = 0
    aggregate_fields: dict[str, dict] = {}
    total_processing_time = 0.0
    completed_invoices: list[tuple[str, object]] = []

    for row in selected:
        document_id = row["document_id"]
        pdf_path = Path(row["pdf_path"])
        result_path = output_dir / f"{document_id}.json"
        if args.skip_completed and result_path.exists():
            skipped_count += 1
            results.append({"document_id": document_id, "status": "skipped_completed"})
            continue

        started = time.monotonic()
        if not args.api_call:
            result = {
                "document_id": document_id,
                "pdf_path": str(pdf_path),
                "processing_status": "dry_run",
                "api_called": False,
            }
            status = "dry_run"
        else:
            try:
                invoice_result = process_invoice(pdf_path)
                result = {"document_id": document_id, **invoice_result, "api_called": True}
                status = "completed"
                completed_count += 1
            except Exception as exc:
                result = {
                    "document_id": document_id,
                    "pdf_path": str(pdf_path),
                    "processing_status": "failed",
                    "api_called": True,
                    **sanitize_evaluation_error(exc),
                }
                status = "failed"
                failed_count += 1

        elapsed = round(time.monotonic() - started, 3)
        total_processing_time += elapsed
        result["processing_time_seconds"] = elapsed
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        record = {"document_id": document_id, "status": status, "processing_time_seconds": result["processing_time_seconds"]}
        truth = ground_truth.get(document_id)
        if truth:
            record["has_ground_truth"] = True
            if status == "completed":
                invoice = result.get("invoice", {})
                field_metrics, comparisons = compare_fields(invoice, truth)
                record["field_comparisons"] = comparisons
                record["evidence"] = verify_evidence(invoice, pdf_path)
                for field_name, metric in field_metrics.items():
                    aggregate = aggregate_fields.setdefault(field_name, {"compared": 0, "matched": 0, "abstentions": 0})
                    aggregate["compared"] += metric["compared"]
                    aggregate["matched"] += metric["matched"]
                    aggregate["abstentions"] += metric["abstentions"]
                try:
                    from app.invoice_schema import InvoiceExtraction
                    completed_invoices.append((document_id, InvoiceExtraction.model_validate(invoice)))
                except Exception:
                    pass
        else:
            record["has_ground_truth"] = False
        results.append(record)

    for metric in aggregate_fields.values():
        compared = metric["compared"]
        metric["accuracy"] = round(metric["matched"] / compared, 6) if compared else None
        metric["abstention_accuracy"] = round(metric["abstentions"] / compared, 6) if compared else None

    duplicate_numbers: list[dict] = []
    if completed_invoices:
        from app.invoice_validator import find_duplicate_invoice_numbers
        duplicate_numbers = find_duplicate_invoice_numbers(completed_invoices)

    evidence_records = [record.get("evidence") for record in results if isinstance(record.get("evidence"), dict)]
    evidence_supported = sum(record["supported"] for record in evidence_records)
    evidence_verified = sum(record["verified"] for record in evidence_records)
    ground_truth_count = sum(bool(record.get("has_ground_truth")) for record in results)

    summary = {
        "manifest_count": len(rows),
        "selected_count": len(selected),
        "api_call_enabled": args.api_call,
        "limit": args.limit,
        "completed_count": completed_count,
        "failed_count": failed_count,
        "skipped_count": skipped_count,
        "dry_run_count": sum(record["status"] == "dry_run" for record in results),
        "document_success_rate": round(completed_count / len(selected), 6) if selected else None,
        "average_processing_time_seconds": round(total_processing_time / len(selected), 3) if selected else None,
        "ground_truth_document_count": ground_truth_count,
        "field_metrics": aggregate_fields if ground_truth_count else None,
        "evidence_metrics": {
            "supported": evidence_supported,
            "verified": evidence_verified,
            "support_rate": round(evidence_verified / evidence_supported, 6) if evidence_supported else None,
        },
        "duplicate_invoice_numbers": duplicate_numbers,
        "field_metrics_note": "No accuracy claims without manually verified ground truth." if not ground_truth_count else None,
        "estimated_api_cost": "not available; API usage and pricing must be recorded separately",
        "results": results,
    }
    summary_path = output_dir / "summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"Evaluation summary written: {summary_path}")
    print(f"Selected {len(selected)} document(s); API calls {'enabled' if args.api_call else 'disabled'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
