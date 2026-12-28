"""Local-only PDF inventory tool. It never calls Gemini or transmits text."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.pdf_reader import PDFExtractionError, extract_pdf_text


def stable_document_id(relative_path: Path) -> str:
    return hashlib.sha256(str(relative_path).replace("\\", "/").encode("utf-8")).hexdigest()[:16]


def inventory_directory(dataset_dir: str | Path) -> dict:
    root = Path(dataset_dir).resolve()
    if not root.exists() or not root.is_dir():
        raise FileNotFoundError(f"Dataset directory does not exist: {root}")

    records: list[dict] = []
    for pdf_path in sorted(root.rglob("*.pdf"), key=lambda path: str(path).casefold()):
        relative = pdf_path.relative_to(root)
        content_hash = hashlib.sha256(pdf_path.read_bytes()).hexdigest()
        record: dict = {
            "document_id": stable_document_id(relative),
            "relative_path": relative.as_posix(),
            "file_size": pdf_path.stat().st_size,
            "sha256": content_hash,
        }
        try:
            extracted = extract_pdf_text(pdf_path)
            record.update({
                "page_count": extracted["page_count"],
                "has_selectable_text": extracted["pages_with_text"] > 0,
                "pages_with_text": extracted["pages_with_text"],
                "extraction_status": extracted["status"],
                "corrupt": False,
            })
        except (PDFExtractionError, OSError, RuntimeError) as exc:
            record.update({
                "page_count": None,
                "has_selectable_text": False,
                "pages_with_text": 0,
                "extraction_status": "error",
                "corrupt": True,
                "error": exc.__class__.__name__,
            })
    
        records.append(record)

    duplicates: dict[str, list[str]] = {}
    for record in records:
        duplicates.setdefault(record["sha256"], []).append(record["relative_path"])
    duplicate_groups = [paths for paths in duplicates.values() if len(paths) > 1]

    return {
        "dataset_root": str(root),
        "document_count": len(records),
        "text_documents": sum(bool(r["has_selectable_text"]) for r in records),
        "textless_documents": sum(r["extraction_status"] == "no_extractable_text" for r in records),
        "corrupt_documents": sum(bool(r["corrupt"] ) for r in records),
        "multi_page_documents": sum((r["page_count"] or 0) > 1 for r in records),
        "duplicate_groups": duplicate_groups,
        "documents": records,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inventory local PDFs without Gemini calls.")
    parser.add_argument("dataset_dir", help="Directory containing the invoice PDFs")
    parser.add_argument("-o", "--output", default="evaluation/inventory.json")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = inventory_directory(args.dataset_dir)
        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Inventory written: {output}")
        print(f"Documents: {result['document_count']}; selectable text: {result['text_documents']}; textless: {result['textless_documents']}; corrupt: {result['corrupt_documents']}")
        return 0
    except (FileNotFoundError, PDFExtractionError, OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
