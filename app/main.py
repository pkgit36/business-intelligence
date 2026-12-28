"""Command-line interface for Milestone 1 PDF text extraction."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.pdf_reader import PDFExtractionError, extract_pdf_text, save_extraction_output


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""

    parser = argparse.ArgumentParser(
        description="Extract selectable text from a digitally generated PDF."
    )
    parser.add_argument("input_pdf", help="Path to the input PDF")
    parser.add_argument("-o", "--output", help="Optional JSON or text output path")
    parser.add_argument(
        "--format",
        choices=("json", "text"),
        help="Output format; when omitted it is inferred from the output suffix",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the PDF extraction CLI and return a process exit code."""

    args = build_parser().parse_args(argv)

    try:
        result = extract_pdf_text(args.input_pdf)

        if args.output:
            saved_path = save_extraction_output(result, args.output, args.format)
            print(f"Saved extraction output to: {saved_path}")

        print(
            json.dumps(
                {
                    "file_name": result["file_name"],
                    "page_count": result["page_count"],
                    "pages_with_text": result["pages_with_text"],
                    "status": result["status"],
                },
                ensure_ascii=False,
            )
        )
        return 0
    except (FileNotFoundError, IsADirectoryError, PDFExtractionError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
