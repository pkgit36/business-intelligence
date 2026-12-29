"""PDF selectable-text extraction utilities.

This module deliberately extracts text only; it does not perform OCR or
attempt to interpret document business fields.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, Mapping, TypedDict

import pymupdf


class PDFPage(TypedDict):
    """Extracted text and 1-based position for one PDF page."""

    page_number: int
    text: str


class PDFExtractionResult(TypedDict):
    """Complete extraction result returned by :func:`extract_pdf_text`."""

    file_name: str
    page_count: int
    pages_with_text: int
    status: Literal["success", "no_extractable_text"]
    pages: list[PDFPage]


class PDFExtractionError(Exception):
    """Raised when a PDF cannot be safely opened or read."""


def extract_pdf_text(pdf_path: str | Path) -> PDFExtractionResult:
    """Extract selectable text from a PDF, separately for every 1-based page.

    Args:
        pdf_path: Path to a PDF document.

    Returns:
        A dictionary containing file name, page count, count of text-bearing
        pages, extraction status, and the text for each page.

    Raises:
        FileNotFoundError: If the path does not exist.
        IsADirectoryError: If the path identifies a directory.
        PDFExtractionError: If the file is unreadable, invalid, or not a PDF.
    """

    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF file does not exist: {path}")
    if not path.is_file():
        raise IsADirectoryError(f"Expected a PDF file, got a directory: {path}")

    document: pymupdf.Document | None = None
    try:
        document = pymupdf.open(path)
        return _extract_open_document(document, path.name)
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, RuntimeError) as exc:
        raise PDFExtractionError(f"Unable to open or read PDF '{path}': {exc}") from exc
    except (OSError, PermissionError) as exc:
        raise PDFExtractionError(f"Unable to access PDF '{path}': {exc}") from exc
    finally:
        if document is not None:
            document.close()


def extract_pdf_bytes(content: bytes, file_name: str = "upload.pdf") -> PDFExtractionResult:
    """Validate and extract M1 metadata directly from bounded PDF bytes."""

    if not isinstance(content, bytes) or not content:
        raise PDFExtractionError("PDF content is empty or invalid")
    document: pymupdf.Document | None = None
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
        return _extract_open_document(document, Path(file_name).name)
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, RuntimeError, ValueError) as exc:
        raise PDFExtractionError("Unable to open or read PDF content") from exc
    finally:
        if document is not None:
            document.close()


def _extract_open_document(document: pymupdf.Document, file_name: str) -> PDFExtractionResult:
    pages: list[PDFPage] = []
    try:
        for page_index in range(document.page_count):
            page = document.load_page(page_index)
            pages.append({"page_number": page_index + 1, "text": page.get_text("text").strip()})
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, RuntimeError) as exc:
        raise PDFExtractionError("Unable to read PDF pages") from exc

    pages_with_text = sum(1 for item in pages if item["text"])
    status: Literal["success", "no_extractable_text"] = "success" if pages_with_text else "no_extractable_text"
    return {
        "file_name": file_name,
        "page_count": len(pages),
        "pages_with_text": pages_with_text,
        "status": status,
        "pages": pages,
    }


def save_extraction_output(
    result: Mapping[str, object],
    output_path: str | Path,
    output_format: Literal["json", "text"] | None = None,
) -> Path:
    """Save extraction output as UTF-8 JSON or plain text.

    Args:
        result: The dictionary produced by :func:`extract_pdf_text`.
        output_path: Destination file path.
        output_format: ``"json"`` or ``"text"``. If omitted, inferred from
            the output path suffix (``.json`` for JSON, otherwise text).

    Returns:
        The destination :class:`pathlib.Path`.

    Raises:
        ValueError: If an explicit output format is unsupported.
    """

    path = Path(output_path)
    selected_format = output_format
    if selected_format is None:
        selected_format = "json" if path.suffix.lower() == ".json" else "text"
    if selected_format not in {"json", "text"}:
        raise ValueError("output_format must be 'json' or 'text'")

    path.parent.mkdir(parents=True, exist_ok=True)

    if selected_format == "json":
        content = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    else:
        lines = [
            f"File: {result['file_name']}",
            f"Page count: {result['page_count']}",
            f"Pages with text: {result['pages_with_text']}",
            f"Status: {result['status']}",
            "",
        ]
        pages = result["pages"]
        if isinstance(pages, list):
            for item in pages:
                if isinstance(item, dict):
                    lines.append(f"--- Page {item['page_number']} ---")
                    lines.append(str(item["text"]))
                    lines.append("")
        content = "\n".join(lines)

    path.write_text(content, encoding="utf-8")
    return path
