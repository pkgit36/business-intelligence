from pathlib import Path

import pymupdf
import pytest
from pydantic import ValidationError

from app.ai_main import process_invoice
from app.config import Settings
from app.invoice_extractor import InvoiceExtractorError, PageInput
from app.invoice_schema import InvoiceExtraction


def create_pdf(path: Path, text: str | None) -> Path:
    document = pymupdf.open()
    page = document.new_page(width=300, height=300)
    if text:
        page.insert_text((50, 100), text)
    document.save(path)
    document.close()
    return path


class SuccessfulExtractor:
    def extract_invoice(self, pages: list[PageInput]):
        invoice = InvoiceExtraction.model_validate({
            "invoice_number": "36258",
            "currency": "USD",
            "evidence": [{"field_name": "invoice_number", "page_number": 1, "source_text": "36258"}],
        })
        return invoice, [1], "gemini-test"


class FailingExtractor:
    def extract_invoice(self, pages: list[PageInput]):
        raise InvoiceExtractorError("Mock API failure")


def test_successful_output_metadata_is_written_without_raw_text(tmp_path: Path) -> None:
    pdf = create_pdf(tmp_path / "invoice.pdf", "INVOICE 36258")

    result = process_invoice(pdf, settings=Settings(_env_file=None, gemini_api_key="test", validation_tolerance="0.01"), extractor=SuccessfulExtractor())

    assert result["source_file_name"] == "invoice.pdf"
    assert result["pdf_page_count"] == 1
    assert result["pages_sent_to_model"] == [1]
    assert result["model_name"] == "gemini-test"
    assert result["processing_status"] == "needs_review"
    assert "raw_text" not in result


def test_textless_pdf_is_handled_before_extractor(tmp_path: Path) -> None:
    pdf = create_pdf(tmp_path / "textless.pdf", None)

    try:
        process_invoice(pdf, extractor=SuccessfulExtractor())
    except InvoiceExtractorError as exc:
        assert "no extractable" in str(exc)
    else:
        raise AssertionError("Expected textless PDF to fail")


def test_api_failure_is_propagated(tmp_path: Path) -> None:
    pdf = create_pdf(tmp_path / "invoice.pdf", "INVOICE")

    try:
        process_invoice(pdf, extractor=FailingExtractor())
    except InvoiceExtractorError as exc:
        assert str(exc) == "Mock API failure"
    else:
        raise AssertionError("Expected API failure")


def test_invalid_max_input_chars_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, gemini_api_key="test", max_input_chars=0)


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-0.01"])
def test_invalid_validation_tolerance_is_rejected(value: str) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, gemini_api_key="test", validation_tolerance=value)
