from __future__ import annotations

import json
from pathlib import Path

import pymupdf
import pytest

from app.pdf_reader import PDFExtractionError, extract_pdf_text, save_extraction_output


def create_pdf(path: Path, page_texts: list[str | None]) -> Path:
    """Create a small synthetic PDF for tests."""

    document = pymupdf.open()
    try:
        for index, text in enumerate(page_texts):
            page = document.new_page(width=300, height=300)
            if text:
                page.insert_text((50, 100), text)
        document.save(path)
    finally:
        document.close()
    return path


def test_valid_one_page_pdf(tmp_path: Path) -> None:
    pdf_path = create_pdf(tmp_path / "one.pdf", ["Supplier: Example Traders"])

    result = extract_pdf_text(pdf_path)

    assert result["file_name"] == "one.pdf"
    assert result["page_count"] == 1
    assert result["pages_with_text"] == 1
    assert result["status"] == "success"
    assert result["pages"] == [
        {"page_number": 1, "text": "Supplier: Example Traders"}
    ]


def test_valid_multi_page_pdf_uses_1_based_page_numbers(tmp_path: Path) -> None:
    pdf_path = create_pdf(tmp_path / "multi.pdf", ["First page", "Second page"])

    result = extract_pdf_text(pdf_path)

    assert result["page_count"] == 2
    assert [page["page_number"] for page in result["pages"]] == [1, 2]
    assert [page["text"] for page in result["pages"]] == ["First page", "Second page"]


def test_mixed_pdf_preserves_textless_page(tmp_path: Path) -> None:
    pdf_path = create_pdf(tmp_path / "mixed.pdf", ["Readable text", None])

    result = extract_pdf_text(pdf_path)

    assert result["status"] == "success"
    assert result["pages_with_text"] == 1
    assert result["pages"][0]["text"] == "Readable text"
    assert result["pages"][1] == {"page_number": 2, "text": ""}


def test_document_with_no_extractable_text(tmp_path: Path) -> None:
    pdf_path = create_pdf(tmp_path / "textless.pdf", [None, None])

    result = extract_pdf_text(pdf_path)

    assert result["status"] == "no_extractable_text"
    assert result["pages_with_text"] == 0
    assert [page["text"] for page in result["pages"]] == ["", ""]


def test_empty_pdf_is_reported_as_no_extractable_text(tmp_path: Path) -> None:
    pdf_path = tmp_path / "empty.pdf"
    document = pymupdf.open()
    document.new_page(width=300, height=300)
    document.save(pdf_path)
    document.close()

    result = extract_pdf_text(pdf_path)

    assert result["page_count"] == 1
    assert result["pages_with_text"] == 0
    assert result["status"] == "no_extractable_text"


def test_nonexistent_file_path(tmp_path: Path) -> None:
    missing = tmp_path / "missing.pdf"

    with pytest.raises(FileNotFoundError, match="does not exist"):
        extract_pdf_text(missing)


def test_directory_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(IsADirectoryError, match="directory"):
        extract_pdf_text(tmp_path)


def test_corrupt_or_invalid_pdf(tmp_path: Path) -> None:
    corrupt = tmp_path / "corrupt.pdf"
    corrupt.write_bytes(b"this is not a PDF")

    with pytest.raises(PDFExtractionError, match="Unable to open or read PDF"):
        extract_pdf_text(corrupt)


def test_json_output_is_utf8_and_round_trips(tmp_path: Path) -> None:
    pdf_path = create_pdf(tmp_path / "unicode.pdf", ["Café résumé"])
    result = extract_pdf_text(pdf_path)
    output = tmp_path / "result.json"

    saved = save_extraction_output(result, output)

    assert saved == output
    raw = output.read_text(encoding="utf-8")
    assert "Café résumé" in raw
    assert json.loads(raw) == result


def test_text_output_preserves_page_boundaries(tmp_path: Path) -> None:
    pdf_path = create_pdf(tmp_path / "two-pages.pdf", ["Alpha", "Beta"])
    result = extract_pdf_text(pdf_path)
    output = tmp_path / "result.txt"

    save_extraction_output(result, output)

    text = output.read_text(encoding="utf-8")
    assert "--- Page 1 ---" in text
    assert "--- Page 2 ---" in text
    assert "Alpha" in text
    assert "Beta" in text


def test_output_format_must_be_supported(tmp_path: Path) -> None:
    result = extract_pdf_text(create_pdf(tmp_path / "one.pdf", ["Text"]))

    with pytest.raises(ValueError, match="json.*text"):
        save_extraction_output(result, tmp_path / "bad.out", "xml")  # type: ignore[arg-type]
