"""Separate end-to-end CLI for AI-powered invoice extraction."""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path

from pydantic import ValidationError

from app.config import MissingGeminiAPIKeyError, Settings
from app.invoice_extractor import (
    InvoiceExtractor,
    InvoiceExtractorError,
    PageInput,
)
from app.invoice_validator import validate_invoice
from app.pdf_reader import PDFExtractionError, extract_pdf_text


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Extract one PDF invoice through Google Gemini.")
    parser.add_argument("input_pdf", help="Path to the input PDF")
    parser.add_argument("-o", "--output", help="Optional JSON output path")
    return parser


def process_invoice(
    input_pdf: str | Path,
    settings: Settings | None = None,
    extractor: InvoiceExtractor | None = None,
) -> dict:
    """Process one PDF and return an outer JSON-serializable processing result."""

    effective_settings = settings or Settings()
    pdf_path = Path(input_pdf)
    pdf_result = extract_pdf_text(pdf_path)

    if pdf_result["status"] == "no_extractable_text":
        raise InvoiceExtractorError("The PDF has no extractable selectable text.")

    pages = [
        PageInput(page_number=page["page_number"], text=page["text"])
        for page in pdf_result["pages"]
    ]
    service = extractor or InvoiceExtractor(settings=effective_settings)
    invoice, sent_page_numbers, model_name = service.extract_invoice(pages)

    try:
        findings = validate_invoice(invoice, tolerance=effective_settings.validation_tolerance)
    except Exception:
        raise InvoiceExtractorError("VALIDATION_TOLERANCE must be a finite non-negative decimal value.")

    return {
        "source_file_name": pdf_result["file_name"],
        "pdf_page_count": pdf_result["page_count"],
        "pages_sent_to_model": sent_page_numbers,
        "model_name": model_name,
        "processing_status": "needs_review" if findings else "completed",
        "invoice": invoice.model_dump(mode="json", exclude_none=False),
        "validation_findings": [finding.model_dump(mode="json") for finding in findings],
    }


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    input_path = Path(args.input_pdf)
    default_output = Path("extracted") / f"{input_path.stem}.json"
    output_path = Path(args.output) if args.output else default_output

    try:
        if output_path.resolve() == input_path.resolve():
            raise InvoiceExtractorError("Output path must not overwrite the input PDF.")
        if output_path.suffix.lower() != ".json":
            raise InvoiceExtractorError("Output path must use a .json suffix.")

        effective_settings = Settings()
        result = process_invoice(input_path, settings=effective_settings)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        if output_path.suffix.lower() != ".json":
            raise InvoiceExtractorError("Output path must use a .json suffix.")
        if output_path.exists():
            # Replacing only the generated result is intentional and deterministic.
            pass
        output_path.write_text(
            json.dumps(result, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        finding_count = len(result["validation_findings"])
        print(f"Extraction completed: {output_path}")
        print(f"Validation findings: {finding_count}")
        return 0
    except (
        FileNotFoundError,
        IsADirectoryError,
        PDFExtractionError,
        InvoiceExtractorError,
        OSError,
        ValueError,
        ValidationError,
        MissingGeminiAPIKeyError,
    ) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
