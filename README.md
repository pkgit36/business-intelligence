# Business Intelligence Platform — Milestones 1–2

This repository implements Milestone 1 selectable-text PDF extraction and the Milestone 2 local Gemini invoice-extraction workflow.
It can extract PDF text page by page, parse invoices into a strict Pydantic domain model, validate financial consistency, and write UTF-8 JSON.
It does not perform OCR, database persistence, API hosting, RAG, or later-milestone infrastructure.

## Requirements

- Windows, Linux, or macOS
- Python 3.10 or newer

## Setup

From the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

For a POSIX shell:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

No API key or network service is required. Internet access is only needed to download
Python packages.

## Run the CLI

Place a PDF in `samples/`, then run:

```bash
python -m app.main samples/invoice_01.pdf
```

Save JSON inferred by the `.json` suffix:

```bash
python -m app.main samples/invoice_01.pdf --output extracted/invoice_01.json
```

Save plain text:

```bash
python -m app.main samples/invoice_01.pdf --output extracted/invoice_01.txt
```

An explicit format is also supported:

```bash
python -m app.main samples/invoice_01.pdf --output extracted/invoice_01.out --format json
```

On missing, unreadable, corrupt, or invalid input, the CLI prints one clear error
message and exits with status 1. It does not print a traceback or document contents.

## Reusable Python interface

```python
from app.pdf_reader import extract_pdf_text, save_extraction_output

result = extract_pdf_text("samples/invoice_01.pdf")
save_extraction_output(result, "extracted/invoice_01.json")
```

The result is a dictionary:

```json
{
  "file_name": "invoice_01.pdf",
  "page_count": 2,
  "pages_with_text": 2,
  "status": "success",
  "pages": [
    {"page_number": 1, "text": "Extracted page text"},
    {"page_number": 2, "text": "More extracted text"}
  ]
}
```

Page numbers are 1-based. `pages_with_text` counts pages containing any non-whitespace
text. The status is `success` when at least one page contains text, or
`no_extractable_text` when no page contains selectable text. Textless pages in a mixed
PDF remain present in `pages` with an empty `text` value.

## Text and JSON output

- JSON uses UTF-8, indent 2, and `ensure_ascii=False`.
- Text output includes document metadata and page headings such as `--- Page 1 ---`.
- Page text is extracted with PyMuPDF's `text` extraction method.
- Extraction order may differ from visual reading order in tables or multi-column PDFs.

## Tests

Run all tests:

```bash
python -m pytest -q
```

The test suite creates synthetic PDFs locally and covers:

- One-page and multi-page PDFs
- Mixed and fully textless PDFs
- Empty PDFs
- Missing paths and directories
- Corrupt/invalid PDFs
- UTF-8 JSON and text serialization
- 1-based page numbering

No Gemini API key or network access is used by tests. Tests use mocked Gemini SDK responses and require neither network access nor a Gemini API key. The stabilised suite contains 117 tests covering PDF extraction, Pydantic schema validation, mocked Gemini response handling, party evidence inference, currency ambiguity handling, financial validation, CLI behaviour and evaluation comparisons. No real Gemini API calls or API key are required.

## Limitations

- Only selectable text is extracted.
- Scanned and image-only PDFs are not OCR-processed.
- The reader does not classify documents or extract invoice fields.
- Visual layout and reading order are not reconstructed.
- PyMuPDF extraction behavior can vary across parser versions, and encrypted PDFs may
  require a password that this Milestone 1 interface does not provide.

## Milestone scope

Implemented: Milestone 1 PDF text extraction and Milestone 2 local invoice extraction workflow.

Not included: FastAPI, databases, queues, object storage, frontend, Docker, Kubernetes, and OCR.

# Milestone 2 — AI invoice extraction

The Milestone 2 workflow extends the existing PDF reader with Google Gemini structured JSON extraction.
It is a local CLI only; no API server or infrastructure is added.

## Setup

Install the dependencies:

```powershell
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Set the following variables in `.env`:

```dotenv
GEMINI_API_KEY=replace_me
GEMINI_MODEL=gemini-3.8-flash
MAX_INPUT_CHARS=500000
VALIDATION_TOLERANCE=0.01
```

Create a key in Google AI Studio: https://aistudio.google.com/apikey.
`GEMINI_MODEL` is an example default only and must be available to the configured project. `MAX_INPUT_CHARS` prevents an oversized request, and `VALIDATION_TOLERANCE` controls Decimal reconciliation tolerance.

## Process one approved invoice

```powershell
& ".\.venv\Scripts\python.exe" -m app.ai_main "samples\invoice_Aaron Bergman_36258.pdf" --output "extracted\invoice-result.json"
```

The CLI does not call Gemini for textless PDFs or missing API configuration. Output JSON contains document metadata, the model name, extraction, validation findings, and pages sent; it does not include raw PDF text.

## Tests

```powershell
& ".\.venv\Scripts\python.exe" -m pytest -q
```

Tests use mocked SDK responses and require neither network access nor an API key.

## Dataset inventory and controlled evaluation

See `evaluation/README.md`. Inventory makes no API calls:

```powershell
& ".\.venv\Scripts\python.exe" evaluation\inventory.py "C:\approved-data\invoices" --output evaluation\inventory.json
```

Dry-run evaluation makes no API calls:

```powershell
& ".\.venv\Scripts\python.exe" evaluation\evaluate.py evaluation\manifest.csv --limit 3 --output-dir evaluation\results
```

API calls require explicit opt-in:

```powershell
& ".\.venv\Scripts\python.exe" evaluation\evaluate.py evaluation\manifest.csv --api-call --limit 3 --skip-completed --ground-truth "C:\approved-data\labels.jsonl" --output-dir evaluation\results
```

Do not send confidential invoices until permission and provider data handling have been confirmed. Ground-truth accuracy is not inferred from successful JSON parsing.

## Clean environment verification

```powershell
python -m venv .venv-clean
& ".\.venv-clean\Scripts\python.exe" -m pip install --upgrade pip
& ".\.venv-clean\Scripts\python.exe" -m pip install -r requirements.txt
& ".\.venv-clean\Scripts\python.exe" -m pytest -q
```

Clean verification is offline and does not call Gemini.

## Evaluation metrics

Controlled evaluation reports field-level text and Decimal comparisons, order-independent line-item matches, evidence correctness, coverage, conditional accuracy, abstention, attempted/correct/incorrect counts, completed/needs-review/failed/skipped/dry-run counts, processing time and duplicate invoice numbers. Accuracy metrics are emitted only when manually verified ground truth is supplied.

## Gemini troubleshooting

- Missing key: set `GEMINI_API_KEY` in `.env`.
- Authentication failure: verify the key belongs to an enabled Google AI Studio project.
- Quota or rate limit: wait and retry manually; the application does not retry quota exhaustion.
- Model unavailable: set `GEMINI_MODEL` to a model available to your project and supported for structured JSON output.
- Malformed response: rerun the synthetic/safe sample; local Pydantic validation will reject invalid structured data.
- Safety-blocked response: review the source text and provider safety settings; do not bypass the block.
- Unit tests never call Gemini and require no key.

Before sending confidential invoices, confirm permission and review Gemini provider data use, retention, pricing, and quota terms.

## Stabilisation status

- PyMuPDF is imported through the supported `pymupdf` module.
- The canonical `InvoiceExtraction` Pydantic model remains independent of Gemini-specific types.
- Gemini-specific structured transport schemas and SDK error handling are isolated in `app/invoice_extractor.py`.
- Financial validation preserves review findings instead of rejecting unmodelled legitimate adjustments.
- Evaluation supports field-level, line-item, evidence, abstention and duplicate-number metrics.
- Normal unit tests make no Gemini API calls; the current offline suite passes 117 tests.
- Evidence is field-specific and indexed paths are validated against actual collection indexes and values.
- Evaluation reports coverage, conditional accuracy, abstention, and attempt counts separately.
- Evaluation skip behavior retries failed or malformed results and skips only completed or needs-review results.
- Ambiguous currency symbols remain non-inferred and produce currency review findings rather than an unsupported ISO code.
- Evaluation counts only usable field comparisons as successfully evaluated and separates explicitly null ground truth from missing keys.
- Duplicate detection includes only valid completed or needs-review invoices, including validated skipped existing results.
- Monetary evidence uses label associations, and invoice identifiers and party names use field-appropriate exact matching.