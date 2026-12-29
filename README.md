# Business Intelligence Platform — Milestones 1–3

This repository implements Milestone 1 selectable-text PDF extraction, the Milestone 2 local Gemini invoice-extraction workflow, and the Milestone 3 tenant-aware persistence foundation.
It can extract PDF text page by page, parse invoices into a strict Pydantic domain model, validate financial consistency, write UTF-8 JSON, and persist invoice data in PostgreSQL.
It does not perform OCR, API hosting, authentication, RAG, or worker infrastructure.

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

The M1 PDF CLI and offline unit tests need no API key or database. M2 extraction calls
Gemini, and M3 persistence requires a configured PostgreSQL database. Internet access
is only needed to download Python packages and for explicitly requested provider calls.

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

Tests use mocked Gemini responses and make no provider calls. The default suite
includes M1/M2, mapping, storage-safety, service-cleanup, and repository-context unit
tests. PostgreSQL tests are marked `postgres`; they require a separately configured
test database and are skipped when it is unavailable.

## Limitations

- Only selectable text is extracted.
- Scanned and image-only PDFs are not OCR-processed.
- The reader does not classify documents or extract invoice fields.
- Visual layout and reading order are not reconstructed.
- PyMuPDF extraction behavior can vary across parser versions, and encrypted PDFs may
  require a password that this Milestone 1 interface does not provide.

## Milestone scope

Implemented: Milestone 1 PDF text extraction, Milestone 2 local invoice extraction workflow, and M3 PostgreSQL models/migration, tenant-scoped repositories, local file storage, and ingestion/retry service.

Not included: FastAPI, managed object storage, frontend, Docker, Kubernetes, queues, RAG, or OCR.

## Milestone 3: PostgreSQL and local document storage

M3 requires PostgreSQL. Configure `.env` from `.env.example`, use an application role
with only the required database privileges, and set a private local storage directory:

```dotenv
DATABASE_URL=postgresql+psycopg://app_user:password@localhost:5432/business_intelligence
STORAGE_ROOT=./data/uploads
MAX_UPLOAD_BYTES=20971520
```

Apply or inspect schema revisions with Alembic:

```powershell
& ".\.venv\Scripts\python.exe" -m alembic upgrade head
& ".\.venv\Scripts\python.exe" -m alembic current
```

Create a tenant and retain the returned UUID as trusted local operator context:

```powershell
& ".\.venv\Scripts\python.exe" -m app.m3_cli tenant-create "Example Company" --slug example-company
```

Upload and process an approved PDF. Duplicate content in that tenant returns the
existing document unless `--allow-duplicate` is supplied.

```powershell
& ".\.venv\Scripts\python.exe" -m app.m3_cli upload <tenant-uuid> "samples\invoice.pdf"
& ".\.venv\Scripts\python.exe" -m app.m3_cli retry <tenant-uuid> <document-uuid>
```

Each manual retry records another processing attempt and updates the document's
current invoice. Automatic provider retries are not performed. The source file remains
available after processing failures. A document already marked `processing` cannot be
retried normally. If the prior process has stopped, confirm that first, then use
`--recover-interrupted` to close the old running attempt and start a new one:

```powershell
& ".\.venv\Scripts\python.exe" -m app.m3_cli retry <tenant-uuid> <document-uuid> --recover-interrupted
```

Repository methods require a UUID tenant ID. Queries and mutations scope by tenant
and object ID, and the database composite foreign keys prevent cross-tenant parent or
child associations. The local CLI accepts a trusted tenant UUID and is not an
authentication boundary.

Original PDFs are stored under generated tenant/document UUID keys; the original
filename is display metadata only. Upload streams are read with a `MAX_UPLOAD_BYTES`
bound. The service checks the PDF signature and opens the bytes with the M1 reader
before database registration. Storage reads, deletes, existence checks, and listing
require tenant and document UUIDs. Path traversal, absolute paths, symlinks, and
junctions are rejected. Protect and back up `STORAGE_ROOT` as sensitive financial
data. Raw page text is not persisted. Evidence is retained in the JSONB extraction
snapshot. No RLS protection is claimed.

If registration fails after a new PDF is stored, the service removes that newly
created file. Cleanup failure is logged with the generated storage key and cleanup
exception type; it does not replace the original database error. Files remain after
processing failures. `audit-storage` reports missing and orphan files for one tenant
and does not delete anything:

```powershell
& ".\.venv\Scripts\python.exe" -m app.m3_cli audit-storage <tenant-uuid>
```

Corrupt PDFs are rejected before storage/registration. Textless PDFs are retained as
`needs_review` with `needs_ocr`; no Gemini call is made. A same-tenant, same-content
upload reuses the existing document unless `--allow-duplicate` is given. The same
content in another tenant is independent; matching filenames alone do not count as a
duplicate. Tenant-row locking serializes same-tenant upload registration. One current
invoice per document is enforced by a unique constraint; retries replace its current
header/items/taxes atomically while preserving prior attempt and finding history.

### Tenant-isolation validation

Tenant-scoped repository methods require a UUID tenant context. Lookups and mutations
filter by both tenant ID and object ID; missing context raises `ValueError`, while an
unknown or cross-tenant object returns the same not-found result. Database composite
foreign keys independently prevent cross-tenant document, invoice, attempt, item, tax,
and finding relationships.

The PostgreSQL integration tests are opt-in and require a separate, already-created
test database whose name ends in `_test`. They verify row scoping, composite foreign
keys, ingestion, duplicate handling, provider/persistence failures, retries, source
retention, and storage audit. Each test runs in an outer transaction and rolls it back.
Never point `M3_TEST_DATABASE_URL` at the development database. To run them, set the
two environment variables to the isolated test database URL, apply the migration
there, then run the marker:

```powershell
$env:M3_TEST_DATABASE_URL = "postgresql+psycopg://test_user:password@localhost:5432/business_intelligence_test"
$env:DATABASE_URL = $env:M3_TEST_DATABASE_URL
& ".\.venv\Scripts\python.exe" -m alembic upgrade head
& ".\.venv\Scripts\python.exe" -m alembic current
& ".\.venv\Scripts\python.exe" -m pytest -q -m postgres
& ".\.venv\Scripts\python.exe" -m pytest -q -rs
```

Without `M3_TEST_DATABASE_URL`, PostgreSQL integration tests skip. The default suite
still runs the repository missing-tenant-context unit checks without a database. The
integration suite uses a mocked invoice processor and does not call Gemini.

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
- Unit and PostgreSQL integration tests use a mocked processor and make no provider calls.
- Evidence is field-specific and indexed paths are validated against actual collection indexes and values.
- Evaluation reports coverage, conditional accuracy, abstention, and attempt counts separately.
- Evaluation skip behavior retries failed or malformed results and skips only completed or needs-review results.
- Ambiguous currency symbols remain non-inferred and produce currency review findings rather than an unsupported ISO code.
- Evaluation counts only usable field comparisons as successfully evaluated and separates explicitly null ground truth from missing keys.
- Duplicate detection includes only valid completed or needs-review invoices, including validated skipped existing results.
- Monetary evidence uses label associations, and invoice identifiers and party names use field-appropriate exact matching.
