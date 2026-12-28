from types import SimpleNamespace
from decimal import Decimal

import pytest

from app.config import MissingGeminiAPIKeyError, Settings
from app.invoice_extractor import (
    APIResponseError,
    GeminiResponseError,
    InputSizeLimitError,
    InvoiceExtractor,
    NoExtractableTextError,
    PageInput,
)
from app.invoice_schema import InvoiceExtraction


class MockModels:
    def __init__(self, response: object) -> None:
        self.response = response
        self.calls: list[dict] = []

    def generate_content(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


class MockClient:
    def __init__(self, response: object) -> None:
        self.models = MockModels(response)


def completed_response(invoice: InvoiceExtraction) -> SimpleNamespace:
    return SimpleNamespace(parsed=invoice, text=None, candidates=None)


def test_correct_page_input_is_sent_and_parsed_result_returned() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "36258",
        "evidence": [{"field_name": "invoice_number", "page_number": 1, "source_text": "# 36258"}],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key", gemini_model="test-model")

    parsed, sent_pages, model = InvoiceExtractor(settings=settings, client=client).extract_invoice([
        PageInput(1, "INVOICE\n# 36258"),
        PageInput(2, "   "),
    ])

    assert parsed.invoice_number == "36258"
    assert sent_pages == [1]
    assert model == "test-model"
    call = client.models.calls[0]
    assert call["model"] == "test-model"
    assert "PAGE 1\nINVOICE\n# 36258" in call["contents"]
    assert "PAGE 2" not in call["contents"]


def test_no_text_does_not_call_api() -> None:
    client = MockClient(completed_response(InvoiceExtraction()))
    settings = Settings(_env_file=None, gemini_api_key="test-key")

    with pytest.raises(NoExtractableTextError):
        InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "")])

    assert client.models.calls == []


def test_missing_key_is_clear_when_extraction_is_requested() -> None:
    settings = Settings(_env_file=None, gemini_api_key=None)

    with pytest.raises(MissingGeminiAPIKeyError, match="GEMINI_API_KEY"):
        InvoiceExtractor(settings=settings).extract_invoice([PageInput(1, "Invoice text")])


def test_json_text_fallback_is_validated() -> None:
    response = SimpleNamespace(
        parsed=None,
        text='{"invoice_number":"36258","document_type":"unknown","payment_status":"unknown","items":[],"tax_details":[],"supplier":{},"buyer":{},"evidence":[{"field_name":"invoice_number","page_number":1,"source_text":"36258"}],"missing_or_ambiguous_fields":[]}',
        candidates=None,
    )
    client = MockClient(response)
    settings = Settings(_env_file=None, gemini_api_key="test-key")

    invoice, sent_pages, model = InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "# 36258")])

    assert invoice.invoice_number == "36258"
    assert sent_pages == [1]
    assert model == settings.gemini_model


def test_empty_response_is_handled() -> None:
    client = MockClient(SimpleNamespace(parsed=None, text=None, candidates=None))
    settings = Settings(_env_file=None, gemini_api_key="test-key")

    with pytest.raises(APIResponseError, match="empty response"):
        InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "Invoice")])


def test_malformed_json_is_handled() -> None:
    client = MockClient(SimpleNamespace(parsed=None, text="{bad json", candidates=None))
    settings = Settings(_env_file=None, gemini_api_key="test-key")

    with pytest.raises(APIResponseError, match="malformed JSON"):
        InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "Invoice")])


def test_safety_blocked_response_is_handled() -> None:
    candidate = SimpleNamespace(finish_reason=SimpleNamespace(value="SAFETY"))
    client = MockClient(SimpleNamespace(parsed=None, text=None, candidates=[candidate]))
    settings = Settings(_env_file=None, gemini_api_key="test-key")

    with pytest.raises(APIResponseError, match="safety-blocked"):
        InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "Invoice")])


def test_authentication_error_is_distinct() -> None:
    class MockFailingModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("401 API key invalid")

    class MockFailingClient:
        models = MockFailingModels()

    settings = Settings(_env_file=None, gemini_api_key="test-key")
    with pytest.raises(APIResponseError, match="authentication"):
        InvoiceExtractor(settings=settings, client=MockFailingClient()).extract_invoice([PageInput(1, "Invoice")])


def test_quota_error_is_distinct_from_authentication() -> None:
    class MockFailingModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("429 RESOURCE_EXHAUSTED quota reached")

    class MockFailingClient:
        models = MockFailingModels()

    settings = Settings(_env_file=None, gemini_api_key="test-key")
    with pytest.raises(APIResponseError, match="quota or rate-limit"):
        InvoiceExtractor(settings=settings, client=MockFailingClient()).extract_invoice([PageInput(1, "Invoice")])


def test_transient_service_error_is_distinct() -> None:
    class MockFailingModels:
        def generate_content(self, **kwargs):
            raise RuntimeError("503 service unavailable")

    class MockFailingClient:
        models = MockFailingModels()

    settings = Settings(_env_file=None, gemini_api_key="test-key")
    with pytest.raises(APIResponseError, match="transient-service"):
        InvoiceExtractor(settings=settings, client=MockFailingClient()).extract_invoice([PageInput(1, "Invoice")])


def test_input_size_limit_is_enforced_without_truncation() -> None:
    client = MockClient(completed_response(InvoiceExtraction()))
    settings = Settings(_env_file=None, gemini_api_key="test-key", max_input_chars=10)

    with pytest.raises(InputSizeLimitError, match="configured limit"):
        InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "A much longer invoice")])

    assert client.models.calls == []


def test_evidence_field_must_be_approved() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "36258",
        "evidence": [{"field_name": "internal.secret", "page_number": 1, "source_text": "36258"}],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")
    with pytest.raises(APIResponseError, match="unapproved field"):
        InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "36258")])


def test_conflicting_evidence_is_rejected() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "36258",
        "evidence": [
            {"field_name": "invoice_number", "page_number": 1, "source_text": "36258"},
            {"field_name": "invoice_number", "page_number": 1, "source_text": "36259"},
        ],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")
    with pytest.raises(APIResponseError, match="conflicting evidence"):
        InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "36258 36259")])


def test_missing_evidence_for_important_extracted_field_is_preserved() -> None:
    invoice = InvoiceExtraction.model_validate({"invoice_number": "36258", "evidence": []})
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")

    parsed, _, _ = InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "36258")])

    assert parsed.invoice_number == "36258"
    assert "missing_evidence:invoice_number" in parsed.missing_or_ambiguous_fields


def test_sdk_diagnostic_and_original_exception_cause_are_preserved() -> None:
    original = DiagnosticAPIError(
        400,
        "Invalid response_schema configuration",
        "INVALID_ARGUMENT",
        details={"error": {"code": 400}},
        response_status=400,
    )

    class MockFailingModels:
        def generate_content(self, **kwargs):
            raise original

    class MockFailingClient:
        models = MockFailingModels()

    settings = Settings(_env_file=None, gemini_api_key="test-key")
    with pytest.raises(GeminiResponseError) as caught:
        InvoiceExtractor(settings=settings, client=MockFailingClient()).extract_invoice([PageInput(1, "Invoice")])

    text = str(caught.value)
    assert "exception=DiagnosticAPIError" in text
    assert "http_status=400" in text
    assert "sdk_status=INVALID_ARGUMENT" in text
    assert "response_details_keys=['error']" in text
    assert "invalid-schema/request" in text
    assert caught.value.__cause__ is original


def test_invalid_model_error_is_distinct() -> None:
    original = DiagnosticAPIError(404, "Model gemini-example is not available", "NOT_FOUND")

    class MockFailingModels:
        def generate_content(self, **kwargs):
            raise original

    class MockFailingClient:
        models = MockFailingModels()

    settings = Settings(_env_file=None, gemini_api_key="test-key")
    with pytest.raises(GeminiResponseError, match="invalid-model"):
        InvoiceExtractor(settings=settings, client=MockFailingClient()).extract_invoice([PageInput(1, "Invoice")])


def test_input_size_error_is_distinct() -> None:
    original = DiagnosticAPIError(400, "Prompt is too long and exceeds maximum token count", "INVALID_ARGUMENT")

    class MockFailingModels:
        def generate_content(self, **kwargs):
            raise original

    class MockFailingClient:
        models = MockFailingModels()

    settings = Settings(_env_file=None, gemini_api_key="test-key")
    with pytest.raises(GeminiResponseError, match="input-size"):
        InvoiceExtractor(settings=settings, client=MockFailingClient()).extract_invoice([PageInput(1, "Invoice")])


def test_safety_error_is_distinct() -> None:
    original = DiagnosticAPIError(400, "Prompt blocked for SAFETY reasons", "FAILED_PRECONDITION")

    class MockFailingModels:
        def generate_content(self, **kwargs):
            raise original

    class MockFailingClient:
        models = MockFailingModels()

    settings = Settings(_env_file=None, gemini_api_key="test-key")
    with pytest.raises(GeminiResponseError, match="safety-blocked"):
        InvoiceExtractor(settings=settings, client=MockFailingClient()).extract_invoice([PageInput(1, "Invoice")])


def test_diagnostic_redacts_api_keys() -> None:
    original = DiagnosticAPIError(401, "Authorization: Bearer secret-value", "UNAUTHENTICATED")
    mapped = InvoiceExtractor._map_sdk_error(original)
    assert "secret-value" not in str(mapped)
    assert "<redacted>" in str(mapped)


def test_gemini_transport_schema_is_provider_compatible() -> None:
    from google.genai import types

    from app.invoice_extractor import build_gemini_invoice_schema

    schema = build_gemini_invoice_schema(types)
    serialized = schema.model_dump_json(exclude_none=True)

    assert "additionalProperties" not in serialized
    assert "additional_properties" not in serialized
    assert "$ref" not in serialized
    assert '"required"' in serialized
    assert '"purchase_invoice"' in serialized


class DiagnosticAPIError(RuntimeError):
    def __init__(
        self,
        code: int,
        message: str,
        status: str,
        details: dict | None = None,
        response_status: int | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}
        self.response = SimpleNamespace(status_code=response_status or code)


def test_validation_diagnostics_do_not_include_input_values() -> None:
    from pydantic import ValidationError

    try:
        InvoiceExtraction.model_validate({"invoice_date": "not-a-date", "invoice_number": "SECRET-INVOICE-NUMBER"})
    except ValidationError as exc:
        details = InvoiceExtractor._format_validation_details(exc)
        assert "invoice_date" in details
        assert "SECRET-INVOICE-NUMBER" not in details
        return
    raise AssertionError("Expected Pydantic validation to fail")


def test_ambiguous_currency_symbol_is_normalized() -> None:
    normalized = InvoiceExtractor._normalize_transport_invoice({
        "currency": "$",
        "missing_or_ambiguous_fields": [],
    })

    assert normalized["currency"] is None
    assert "currency" in normalized["missing_or_ambiguous_fields"]


def test_shipping_alias_is_normalized_to_shipping_total() -> None:
    normalized = InvoiceExtractor._normalize_transport_invoice({"shipping_fee": "11.13"})
    assert normalized["shipping_total"] == "11.13"
    assert "shipping_fee" not in normalized


def test_shipping_evidence_supports_shipping_total() -> None:
    from app.evidence import evidence_supports_value
    assert evidence_supports_value("shipping_total", "Shipping: $11.13", "11.13") is True


def test_evidence_must_reference_supplied_verbatim_text() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "36258",
        "evidence": [{"field_name": "invoice_number", "page_number": 1, "source_text": "invented text"}],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")
    with pytest.raises(APIResponseError, match="not verbatim"):
        InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "Real invoice text")])


def test_supplier_party_evidence_alias_supports_supplier_name() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "36258",
        "supplier": {"name": "SuperStore"},
        "evidence": [
            {"field_name": "invoice_number", "page_number": 1, "source_text": "36258"},
            {"field_name": "supplier", "page_number": 1, "source_text": "SuperStore"},
        ],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")

    parsed, _, _ = InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "36258 SuperStore")])
    assert parsed.supplier.name == "SuperStore"


def test_party_names_verbatim_in_page_gain_evidence() -> None:
    invoice = InvoiceExtraction.model_validate({
        "supplier": {"name": "SuperStore"},
        "buyer": {"name": "Aaron Bergman"},
        "evidence": [],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")

    parsed, _, _ = InvoiceExtractor(settings=settings, client=client).extract_invoice([
        PageInput(1, "SuperStore\nBill To:\nAaron Bergman"),
    ])

    evidence_fields = {item.field_name for item in parsed.evidence}
    assert "supplier.name" in evidence_fields
    assert "buyer.name" in evidence_fields
    assert "missing_evidence:supplier.name" not in parsed.missing_or_ambiguous_fields
    assert "missing_evidence:buyer.name" not in parsed.missing_or_ambiguous_fields


def test_unrelated_invoice_number_evidence_is_marked_unresolved() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_number": "36258",
        "supplier": {"name": "SuperStore"},
        "evidence": [{"field_name": "invoice_number", "page_number": 1, "source_text": "SuperStore"}],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")
    parsed, _, _ = InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "36258 SuperStore")])
    assert "missing_evidence:invoice_number" in parsed.missing_or_ambiguous_fields


def test_valid_indexed_line_item_evidence_is_accepted() -> None:
    invoice = InvoiceExtraction.model_validate({
        "items": [{"description": "Chair", "quantity": "1", "unit_price": "48.71", "line_total": "48.71"}],
        "evidence": [{"field_name": "items.0.quantity", "page_number": 1, "source_text": "1"}],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")
    parsed, _, _ = InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "Chair 1 48.71")])
    assert parsed.items[0].quantity == 1


def test_out_of_range_indexed_evidence_is_marked_unresolved() -> None:
    invoice = InvoiceExtraction.model_validate({
        "items": [{"description": "Chair"}],
        "evidence": [{"field_name": "items.999.quantity", "page_number": 1, "source_text": "1"}],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")
    parsed, _, _ = InvoiceExtractor(settings=settings, client=client).extract_invoice([PageInput(1, "Chair 1")])
    assert "missing_evidence:items.999.quantity" in parsed.missing_or_ambiguous_fields


def test_textual_invoice_and_due_dates_gain_matching_evidence() -> None:
    invoice = InvoiceExtraction.model_validate({
        "invoice_date": "2016-01-25",
        "due_date": "2016-01-31",
        "evidence": [
            {"field_name": "invoice_date", "page_number": 1, "source_text": "January 25, 2016"},
            {"field_name": "due_date", "page_number": 1, "source_text": "January 31, 2016"},
        ],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")

    parsed, _, _ = InvoiceExtractor(settings=settings, client=client).extract_invoice([
        PageInput(1, "Invoice Date January 25, 2016 Due Date January 31, 2016"),
    ])

    assert "missing_evidence:invoice_date" not in parsed.missing_or_ambiguous_fields
    assert "missing_evidence:due_date" not in parsed.missing_or_ambiguous_fields


def test_subtotal_evidence_label_is_not_confused_with_total() -> None:
    from app.evidence import evidence_supports_value
    assert evidence_supports_value("subtotal", "Subtotal: $100.00\nTax: $10.00\nTotal: $110.00", "100.00") is True
    assert evidence_supports_value("subtotal", "Total: $100.00", "100.00") is False


def test_multi_amount_evidence_without_clear_label_is_unresolved() -> None:
    from app.evidence import evidence_supports_value
    assert evidence_supports_value("subtotal", "100.00 10.00 110.00", "100.00") is False


def test_identifier_and_party_names_require_token_boundaries() -> None:
    from app.evidence import evidence_supports_value
    assert evidence_supports_value("invoice_number", "INV-1", "INV-1") is True
    assert evidence_supports_value("invoice_number", "INV-100", "INV-1") is False
    assert evidence_supports_value("supplier.name", "SuperStore", "SuperStore") is True
    assert evidence_supports_value("supplier.name", "SuperStoreX", "SuperStore") is False


def test_invoice_number_hash_prefix_is_supported() -> None:
    from app.evidence import evidence_supports_value

    assert evidence_supports_value("invoice_number", "# 36258", "36258") is True
    assert evidence_supports_value("invoice_number", "Invoice # 36258", "36258") is True
    assert evidence_supports_value("invoice_number", "Order 36258", "36258") is False


def test_party_alias_and_canonical_evidence_do_not_conflict() -> None:
    invoice = InvoiceExtraction.model_validate({
        "buyer": {"name": "Aaron Bergman"},
        "evidence": [
            {"field_name": "buyer", "page_number": 1, "source_text": "Aaron Bergman"},
            {"field_name": "buyer.name", "page_number": 1, "source_text": "Aaron Bergman"},
        ],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")

    parsed, _, _ = InvoiceExtractor(settings=settings, client=client).extract_invoice([
        PageInput(1, "Aaron Bergman"),
    ])
    assert parsed.buyer.name == "Aaron Bergman"


def test_summary_shipping_amount_is_corrected_from_footer_labels() -> None:
    invoice = InvoiceExtraction.model_validate({
        "subtotal": "48.71", "tax_total": "11.13", "discount_total": "9.74",
        "shipping_total": "50.10", "total_amount": "50.10",
        "evidence": [{"field_name": "shipping_total", "page_number": 1, "source_text": "$50.10"}],
    })
    page = PageInput(1, "$48.71\n$9.74\n$11.13\n$50.10\nSubtotal:\nDiscount (20%):\nShipping:\nTotal:")

    InvoiceExtractor._correct_summary_amounts(invoice, [page])

    assert invoice.shipping_total == Decimal("11.13")
    assert invoice.tax_total is None


def test_multiline_supplier_evidence_is_verified_line_aware() -> None:
    invoice = InvoiceExtraction.model_validate({
        "supplier": {"name": "Your Business Name"},
        "evidence": [{
            "field_name": "supplier",
            "page_number": 1,
            "source_text": "Your Business Name\n1 Main St.\nBevery Hills, CA 90210",
        }],
    })
    client = MockClient(completed_response(invoice))
    settings = Settings(_env_file=None, gemini_api_key="test-key")

    parsed, _, _ = InvoiceExtractor(settings=settings, client=client).extract_invoice([
        PageInput(1, "Your Business Name\n1 Main St.\nBevery Hills, CA 90210"),
    ])
    assert parsed.supplier.name == "Your Business Name"
