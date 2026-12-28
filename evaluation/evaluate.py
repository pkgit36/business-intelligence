"""Controlled invoice evaluation with an explicit opt-in API-call flag."""

from __future__ import annotations

import argparse
import csv
import json
import sys
import time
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
    manifest = Path(args.manifest)
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    with manifest.open("r", encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))

    if args.limit < 1:
        raise ValueError("--limit must be at least 1")
    ground_truth = load_ground_truth(args.ground_truth)
    selected = rows[: args.limit]
    results: list[dict] = []

    for row in selected:
        document_id = row["document_id"]
        pdf_path = Path(row["pdf_path"])
        result_path = output_dir / f"{document_id}.json"
        if args.skip_completed and result_path.exists():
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
            except Exception as exc:
                result = {
                    "document_id": document_id,
                    "pdf_path": str(pdf_path),
                    "processing_status": "failed",
                    "api_called": True,
                    "error_type": exc.__class__.__name__,
                }
                status = "failed"

        elapsed = time.monotonic() - started
        result["processing_time_seconds"] = round(elapsed, 3)
        result_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        record = {"document_id": document_id, "status": status, "processing_time_seconds": result["processing_time_seconds"]}
        truth = ground_truth.get(document_id)
        if truth:
            record["has_ground_truth"] = True
            expected = truth
            if status == "completed":
                invoice = result.get("invoice", {})
                record["invoice_number_match"] = str(expected.get("invoice_number") or "") == str(invoice.get("invoice_number") or "")
                record["invoice_date_match"] = str(expected.get("invoice_date") or "") == str(invoice.get("invoice_date") or "")
                record["currency_match"] = str(expected.get("currency") or "") == str(invoice.get("currency") or "")
        else:
            record["has_ground_truth"] = False
        results.append(record)

    summary = {
        "manifest_count": len(rows),
        "selected_count": len(selected),
        "api_call_enabled": args.api_call,
        "limit": args.limit,
        "field_metrics_note": "No accuracy claims without manually verified ground truth.",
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
