"""Controlled invoice evaluation with an explicit opt-in API-call flag."""

from __future__ import annotations

import argparse
import csv
import json
import re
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
            records = {}
            for row in csv.DictReader(handle):
                document_id = str(row.get("document_id", "")).strip()
                if not document_id:
                    raise ValueError("ground-truth document_id is empty")
                if document_id in records:
                    raise ValueError(f"duplicate ground-truth document_id: {document_id}")
                records[document_id] = dict(row)
            return records

    records: dict[str, dict] = {}
    with truth_path.open("r", encoding="utf-8") as handle:
        if truth_path.suffix.lower() == ".jsonl":
            for line in handle:
                if line.strip():
                    item = json.loads(line)
                    document_id = str(item["document_id"])
                    if document_id in records:
                        raise ValueError(f"duplicate ground-truth document_id: {document_id}")
                    records[document_id] = item
        else:
            data = json.loads(handle.read())
            for item in data if isinstance(data, list) else data.values():
                document_id = str(item["document_id"])
                if document_id in records:
                    raise ValueError(f"duplicate ground-truth document_id: {document_id}")
                records[document_id] = item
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
        "invoice_number": "invoice_number", "invoice_date": "invoice_date",
        "supplier": "supplier", "buyer": "buyer", "currency": "currency",
        "subtotal": "subtotal", "tax_total": "tax_total",
        "discount_total": "discount_total", "total_amount": "total_amount",
    }
    metrics: dict[str, dict] = {}
    comparisons: dict[str, bool] = {}

    def new_metric() -> dict:
        return {"applicable": 0, "attempted": 0, "correct": 0, "incorrect": 0,
                "abstentions": 0, "correct_absences": 0}

    def add_scalar_metric(field_name: str, expected: object, actual: object) -> None:
        metric = metrics.setdefault(field_name, new_metric())
        metric["applicable"] += 1
        if expected is None:
            if actual is None or actual == "":
                metric["correct_absences"] += 1
                comparisons[field_name] = True
            else:
                metric["incorrect"] += 1
                comparisons[field_name] = False
            return
        if actual is None or actual == "":
            metric["abstentions"] += 1
            comparisons[field_name] = False
            return
        metric["attempted"] += 1
        matched = scalar_match(field_name, actual, expected)
        comparisons[field_name] = matched
        metric["correct" if matched else "incorrect"] += 1

    for field, invoice_key in field_map.items():
        truth_key = field
        if field == "discount_total":
            if "discount_total" in truth:
                truth_key = "discount_total"
            elif "discount" in truth:
                truth_key = "discount"
            else:
                continue
        elif field not in truth:
            continue

        expected = parse_ground_truth_value(truth[truth_key])
        actual = invoice.get(invoice_key)
        if field in {"supplier", "buyer"}:
            actual = actual.get("name") if isinstance(actual, dict) else actual
            if isinstance(expected, dict):
                expected = expected.get("name")
        add_scalar_metric(field, expected, actual)

    truth_items = truth.get("line_items", truth.get("items"))
    truth_items = parse_ground_truth_value(truth_items)
    actual_items = invoice.get("items") if isinstance(invoice.get("items"), list) else []
    if isinstance(truth_items, list):
        unmatched_actual = list(range(len(actual_items)))
        matched_pairs: list[tuple[int, int]] = []
        missing_indices: list[int] = []

        for ti, expected_item in enumerate(truth_items):
            if not isinstance(expected_item, dict):
                continue
            candidates: list[tuple[int, int, int]] = []
            for ai in unmatched_actual:
                actual_item = actual_items[ai]
                if not isinstance(actual_item, dict):
                    continue
                if normalize_text(actual_item.get("description")) != normalize_text(expected_item.get("description")):
                    continue
                mismatch_count = sum(
                    1 for key in ("quantity", "unit_price", "line_total")
                    if key in expected_item and not scalar_match(key, actual_item.get(key), expected_item[key])
                )
                candidates.append((0, mismatch_count, ai))
            if not candidates:
                missing_indices.append(ti)
                continue
            candidates.sort(key=lambda candidate: (candidate[0], candidate[1], candidate[2]))
            _, _, ai = candidates[0]
            unmatched_actual.remove(ai)
            matched_pairs.append((ti, ai))

        line_metrics = metrics.setdefault("line_items", new_metric())
        line_metrics.update({
            "missing_predicted": len(missing_indices),
            "extra_predicted": len(unmatched_actual),
            "matched_items": len(matched_pairs),
        })

        for line_field in ("description", "quantity", "unit_price", "line_total"):
            field_name = f"line_items.{line_field}"
            for ti, expected_item in enumerate(truth_items):
                if not isinstance(expected_item, dict) or line_field not in expected_item:
                    continue
                metric = metrics.setdefault(field_name, new_metric())
                expected = expected_item[line_field]
                metric["applicable"] += 1
                matched_ai = next((ai for gt_ai, ai in matched_pairs if gt_ai == ti), None)
                if matched_ai is None:
                    metric["abstentions"] += 1
                    comparisons[field_name] = False
                    continue
                actual = actual_items[matched_ai].get(line_field)
                if expected is None:
                    if actual is None or actual == "":
                        metric["correct_absences"] += 1
                        comparisons[field_name] = True
                    else:
                        metric["incorrect"] += 1
                        comparisons[field_name] = False
                elif actual is None or actual == "":
                    metric["abstentions"] += 1
                    comparisons[field_name] = False
                else:
                    metric["attempted"] += 1
                    matched = scalar_match(line_field, actual, expected)
                    comparisons[field_name] = matched
                    metric["correct" if matched else "incorrect"] += 1

    for metric in metrics.values():
        applicable = metric["applicable"]
        attempted = metric["attempted"]
        metric["coverage"] = round(attempted / applicable, 6) if applicable else None
        metric["conditional_accuracy"] = round(metric["correct"] / attempted, 6) if attempted else None
        metric["abstention_rate"] = round(metric["abstentions"] / applicable, 6) if applicable else None

    return metrics, comparisons


def verify_evidence(invoice: dict, pdf_path: Path, truth: dict | None = None) -> dict:
    evidence = invoice.get("evidence") if isinstance(invoice.get("evidence"), list) else []
    if not evidence:
        return {"supported": 0, "verified": 0, "different_from_label": 0, "support_rate": None}
    try:
        from app.pdf_reader import extract_pdf_text
        from app.evidence import evidence_supports_value, resolve_field
        extracted = extract_pdf_text(pdf_path)
        page_text = {page["page_number"]: page["text"] for page in extracted["pages"]}
    except Exception:
        return {"supported": 0, "verified": 0, "different_from_label": 0, "support_rate": None}

    valid = [item for item in evidence if isinstance(item, dict)]
    verified = 0
    different = 0
    for item in valid:
        field_name = item.get("field_name")
        page = item.get("page_number")
        source = item.get("source_text")
        page_text_value = page_text.get(page)
        if not isinstance(field_name, str) or not isinstance(source, str) or not isinstance(page_text_value, str):
            continue
        if normalize_text(source) not in normalize_text(page_text_value):
            continue
        resolution_name = "supplier.name" if field_name == "supplier" else "buyer.name" if field_name == "buyer" else field_name
        resolved, value = resolve_field(invoice, resolution_name)
        if resolved and evidence_supports_value(resolution_name, source, value):
            verified += 1
        if truth:
            truth_field = "discount_total" if resolution_name == "discount_total" else resolution_name
            if truth_field in truth:
                truth_value = truth[truth_field]
                if truth_value is not None and not evidence_supports_value(resolution_name, source, truth_value):
                    different += 1
    total = len(valid)
    return {"supported": total, "verified": verified, "different_from_label": different, "support_rate": round(verified / total, 6) if total else None}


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


SAFE_DOCUMENT_ID = re.compile(r"^[A-Za-z0-9_-]+$")


def validate_manifest(manifest: Path) -> tuple[list[dict], list[dict]]:
    valid: list[dict] = []
    invalid: list[dict] = []
    try:
        with manifest.open("r", encoding="utf-8", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None or not {"document_id", "pdf_path"}.issubset(set(reader.fieldnames)):
                raise ValueError("manifest requires document_id and pdf_path headers")
            for row_number, row in enumerate(reader, start=2):
                document_id = (row.get("document_id") or "").strip()
                pdf_text = (row.get("pdf_path") or "").strip()
                reason = None
                if not document_id or not pdf_text:
                    reason = "document_id and pdf_path must be non-empty"
                elif not SAFE_DOCUMENT_ID.fullmatch(document_id):
                    reason = "document_id contains unsafe characters"
                else:
                    pdf_path = Path(pdf_text)
                    if not pdf_path.is_file():
                        reason = "pdf_path does not exist or is not a file"
                if reason:
                    invalid.append({"row": row_number, "document_id": document_id, "error": reason})
                else:
                    valid.append({"document_id": document_id, "pdf_path": str(pdf_path)})
    except (OSError, csv.Error) as exc:
        raise ValueError(f"unable to read manifest: {exc.__class__.__name__}") from exc
    return valid, invalid


def existing_result_is_successful(result_path: Path) -> bool:
    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return False
        if data.get("processing_status") not in {"completed", "needs_review"}:
            return False
        invoice_data = data.get("invoice")
        if not isinstance(invoice_data, dict):
            return False
        from app.invoice_schema import InvoiceExtraction
        InvoiceExtraction.model_validate(invoice_data)
        return True
    except Exception:
        return False


def load_existing_successful_invoice(document_id: str, result_path: Path) -> object | None:
    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return None
        if data.get("processing_status") not in {"completed", "needs_review"}:
            return None
        invoice_data = data.get("invoice")
        if not isinstance(invoice_data, dict):
            return None
        from app.invoice_schema import InvoiceExtraction
        invoice = InvoiceExtraction.model_validate(invoice_data)
        return (document_id, invoice)
    except Exception:
        return None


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
        rows, invalid_rows = validate_manifest(manifest)
    except (OSError, ValueError) as exc:
        print(f"Evaluation could not run: {exc}", file=sys.stderr)
        return 1
    try:
        ground_truth = load_ground_truth(args.ground_truth)
    except (FileNotFoundError, json.JSONDecodeError, csv.Error, KeyError, ValueError) as exc:
        print(f"Evaluation could not run: ground truth invalid: {exc.__class__.__name__}: {exc}", file=sys.stderr)
        return 1

    selected = rows[: args.limit]
    results: list[dict] = []
    completed_count = 0
    failed_count = 0
    skipped_count = 0
    needs_review_count = 0
    attempted_count = 0
    successfully_evaluated_count = 0
    aggregate_fields: dict[str, dict] = {}
    total_processing_time = 0.0
    completed_invoices: list[tuple[str, object]] = []

    for row in selected:
        document_id = row["document_id"]
        pdf_path = Path(row["pdf_path"])
        result_path = output_dir / f"{document_id}.json"
        result = None
        invoice_result = None
        status = None

        if args.skip_completed:
            skipped_invoice = load_existing_successful_invoice(document_id, result_path)
            if skipped_invoice is not None:
                skipped_count += 1
                completed_invoices.append(skipped_invoice)
                results.append({"document_id": document_id, "status": "skipped", "processing_time_seconds": 0.0})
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
            attempted_count += 1
            try:
                invoice_result = process_invoice(pdf_path)
                pipeline_status = str(invoice_result.get("processing_status", "completed"))
                if pipeline_status == "needs_review":
                    status = "needs_review"
                    needs_review_count += 1
                else:
                    status = "completed"
                    completed_count += 1
                result = {"document_id": document_id, **invoice_result, "api_called": True}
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
        if isinstance(truth, dict):
            record["has_ground_truth"] = True
            if status in {"completed", "needs_review"}:
                invoice = result.get("invoice", {})
                if isinstance(invoice, dict):
                    field_metrics, comparisons = compare_fields(invoice, truth)
                    record["field_comparisons"] = comparisons
                    record["evidence"] = verify_evidence(invoice, pdf_path, truth)
                    has_applicable_comparison = any(
                        metric.get("applicable", 0) > 0
                        for metric in field_metrics.values()
                    )
                    if has_applicable_comparison:
                        successfully_evaluated_count += 1
                    for field_name, metric in field_metrics.items():
                        aggregate = aggregate_fields.setdefault(field_name, {"applicable": 0, "attempted": 0, "correct": 0, "incorrect": 0, "abstentions": 0, "correct_absences": 0})
                        for key in ("applicable", "attempted", "correct", "incorrect", "abstentions", "correct_absences"):
                            aggregate[key] += metric.get(key, 0)
                        for key in ("missing_predicted", "extra_predicted", "matched_items"):
                            aggregate[key] = aggregate.get(key, 0) + metric.get(key, 0)
        else:
            record["has_ground_truth"] = False

        if status in {"completed", "needs_review"} and isinstance(invoice_result, dict):
            invoice_data = invoice_result.get("invoice")
            if isinstance(invoice_data, dict):
                try:
                    from app.invoice_schema import InvoiceExtraction
                    completed_invoices.append((document_id, InvoiceExtraction.model_validate(invoice_data)))
                except Exception:
                    pass
        results.append(record)

    for metric in aggregate_fields.values():
        applicable = metric["applicable"]
        attempted = metric["attempted"]
        metric["coverage"] = round(attempted / applicable, 6) if applicable else None
        metric["conditional_accuracy"] = round(metric["correct"] / attempted, 6) if attempted else None
        metric["abstention_rate"] = round(metric["abstentions"] / applicable, 6) if applicable else None

    duplicate_groups: dict[tuple[str, str], list[str]] = {}
    for document_id, invoice in completed_invoices:
        supplier_name = invoice.supplier.name
        invoice_number = invoice.invoice_number
        if supplier_name and invoice_number:
            key = (normalize_text(supplier_name), normalize_text(invoice_number))
            duplicate_groups.setdefault(key, []).append(document_id)
    duplicate_numbers = [
        {"supplier": key[0], "invoice_number": key[1], "document_ids": sorted(set(ids))}
        for key, ids in duplicate_groups.items() if len(set(ids)) > 1
    ]

    evidence_records = [record.get("evidence") for record in results if isinstance(record.get("evidence"), dict)]
    evidence_supported = sum(record["supported"] for record in evidence_records)
    evidence_verified = sum(record["verified"] for record in evidence_records)
    ground_truth_count = sum(bool(record.get("has_ground_truth")) for record in results)

    summary = {
        "manifest_count": len(rows) + len(invalid_rows),
        "valid_row_count": len(rows),
        "invalid_row_count": len(invalid_rows),
        "invalid_rows": invalid_rows,
        "attempted_count": attempted_count,
        "successfully_processed_count": completed_count + needs_review_count,
        "needs_review_count": needs_review_count,
        "successfully_evaluated_count": successfully_evaluated_count,
        "extraction_success_rate": round((completed_count + needs_review_count) / attempted_count, 6) if attempted_count else None,
        "completed_count": completed_count,
        "failed_count": failed_count,
        "skipped_count": skipped_count,
        "dry_run_count": sum(record["status"] == "dry_run" for record in results),
        "average_processing_time_seconds": round(total_processing_time / attempted_count, 3) if attempted_count else None,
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
