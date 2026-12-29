# Milestones and validation

## Status summary

| Milestone | Status | Evidence and boundary |
| --- | --- | --- |
| M1: PDF text extraction | Implemented | Page-by-page PyMuPDF extraction, status/output handling and synthetic PDF tests. |
| M2: Invoice extraction and validation | Implemented | Gemini structured adapter, canonical Pydantic schema, validation/evidence and evaluation tooling. Provider calls are opt-in in evaluation and mocked in unit tests. |
| M3: Tenant-aware persistence and ingestion | Implemented in repository | PostgreSQL models/migration, scoped repositories, local storage, ingestion, attempts, retry/recovery and report-only audit. PostgreSQL integration validation requires an isolated test database. |
| M4: Business intelligence query interface | Planned; not started | No natural-language business query, RAG or constrained-SQL interface is implemented. |

## M1 — PDF text extraction

`app.pdf_reader.extract_pdf_text()` extracts selectable text from each PDF page using PyMuPDF and returns 1-based page numbers, page count, `pages_with_text`, filename and status. A PDF with no selectable text is returned with `no_extractable_text`; no OCR is attempted. `save_extraction_output()` writes UTF-8 JSON or plain text. `python -m app.main` exposes the same behavior as a CLI and returns an error status for missing, unreadable, corrupt or invalid inputs.

The tests create PDFs locally and cover single/multiple pages, mixed and textless pages, invalid inputs and output serialization. M1 has no Gemini or database dependency at runtime.

## M2 — AI invoice extraction and validation

`app.ai_main` combines PDF text extraction, Gemini structured output and deterministic invoice validation. `app.invoice_extractor` contains provider-specific transport and error handling; `app.invoice_schema.InvoiceExtraction` is the canonical provider-independent Pydantic model. It includes parties, invoice identifiers/dates, currency, totals, line items, tax details, field evidence and missing/ambiguous fields.

Financial values use `Decimal` and reconciliation uses `VALIDATION_TOLERANCE`. Findings preserve values for review rather than implying that every JSON response is correct. The local CLI can write an extraction result; using it for selectable-text input can make a Gemini request. The evaluation inventory and dry-run do not call Gemini; a controlled API run requires `--api-call`. Unit tests use mocked SDK responses. Accuracy requires manually reviewed ground truth.

## M3 — Tenant-aware persistence and ingestion

M3 uses SQLAlchemy and psycopg with Alembic. The migration revision currently present is `20261229_0001`. Tables are tenants, documents, invoices, invoice line items, invoice tax details, processing attempts and validation findings. UUID ownership, tenant-scoped repository methods and composite foreign keys provide application and relational tenant boundaries. RLS is not claimed.

The local CLI can create a tenant, upload a bounded PDF, retry processing, recover a confirmed interrupted attempt and audit storage. The service validates the PDF before registration, stores the original under a generated UUID key, records attempts and persists the canonical invoice and findings. Same-tenant duplicate detection is based on SHA-256 file content and can be bypassed with `--allow-duplicate`. A retry replaces the current invoice/items/taxes atomically in PostgreSQL while preserving the attempt history. If initial database registration fails after the new object is stored, compensating cleanup is attempted. Storage audit only reports missing/orphaned files.

Textless uploaded PDFs can be retained as `needs_review` with `needs_ocr`; that status is a review outcome, not a processing exception. Files remain available after processing failures. Retry does not run automatically.

### Storage path hardening evidence and limitation

The current implementation checks path components for symlinks and Windows junctions before resolution. Tenant-directory, `documents`-directory and UUID-named document-entry link cases are covered by regression tests. The Windows test run below used junctions because this host refused symbolic-link creation with `WinError 1314`. The link-boundary behavior was exercised, but the actual symbolic-link cases have not yet been run on Linux or another symlink-capable host. Do not treat the Windows junction run as Linux symlink evidence, and do not claim protection from all concurrent filesystem races.

### Historical validation record (before junction compatibility fix)

- Date: 2026-12-29
- Commit: `1445f94` (the implementation commit under validation)
- Platform: Windows workspace, Python 3.14
- Storage command: `& ".\.venv\Scripts\python.exe" -m pytest -q -rs --tb=short -p no:cacheprovider --basetemp ".pytest-tmp-m3-storage-20261229-b" tests/test_document_storage.py`
- Storage result: 17 passed; 0 failed; 0 skipped. Windows junction fallback exercised link rejection after symbolic-link creation was refused.
- Full-suite command: `& ".\.venv\Scripts\python.exe" -m pytest -q -rs --tb=short -p no:cacheprovider --basetemp ".pytest-tmp-m3-full-20261229"`
- Full-suite result: 156 passed; 15 skipped; 0 failed. The 15 skips are PostgreSQL integration cases because `M3_TEST_DATABASE_URL` was not configured.
- PostgreSQL server version: not tested in this validation run.
- Execution: local workspace validation; no CI workflow result is claimed.

These are dated results, not a permanent test count. Re-run the commands in [development and testing](development-and-testing.md) after changes.

### Latest local validation record

- Date: 2026-12-29
- Git HEAD: `d2c66c7` (`M3 Fixes`); the compatibility fix and tests were uncommitted worktree changes during this run.
- Platform/interpreter: Windows, Python 3.14.6. Python 3.10 and 3.11 are not installed on this host; Python 3.9 is below the project minimum.
- Storage command: `& ".\.venv\Scripts\python.exe" -m pytest -q -rs --tb=short -p no:cacheprovider --basetemp ".pytest-tmp-m3-final-storage-2" tests/test_document_storage.py`
- Storage result: 19 passed; 0 failed; 0 skipped. The four link-path regressions used Windows junctions because symlink creation was refused. A separate test forced `Path.is_junction()` false and verified junction detection from `lstat()` reparse attributes.
- Full-suite command: `& ".\.venv\Scripts\python.exe" -m pytest -q -rs --tb=short -p no:cacheprovider --basetemp ".pytest-tmp-m3-final-full-2"`
- Full-suite result: 158 passed; 15 skipped; 0 failed. All skips are PostgreSQL integration cases because `M3_TEST_DATABASE_URL` was unset.
- PostgreSQL server version: not tested; no isolated test database URL was configured.
- Linux symbolic-link run: not available in this workspace; no CI workflow is present to run it.
- Compile and `git diff --check`: passed.
- Execution: local workspace; not CI.

The `lstat()` fallback was exercised on Python 3.14 by forcing the newer `Path.is_junction()` API to return false while checking a real Windows junction. This is fallback coverage, not an actual Python 3.10/3.11 run.

### PostgreSQL-enabled full-suite result (project-owner report)

- Platform: Windows PowerShell (from the provided command transcript).
- Commit SHA: not present in the transcript.
- Python/PostgreSQL versions: not present in the transcript.
- Commands reported:
  - `& ".\.venv\Scripts\python.exe" -m pytest -q -rs --tb=short` — 173 passed, 0 skipped, 0 failed.
  - `& ".\.venv\Scripts\python.exe" -m pytest -q` — 173 passed, 0 skipped, 0 failed.
- Source: project-owner-provided local test output; not independently rerun in this documentation update.

The 173-test result is consistent with the 158 passed plus 15 skipped result when `M3_TEST_DATABASE_URL` is unset: the reported run had the PostgreSQL integration tests enabled. For a repeatable run, set both `M3_TEST_DATABASE_URL` and `DATABASE_URL` to the same isolated database ending in `_test`, apply Alembic migrations there, and run the commands in [development and testing](development-and-testing.md).

### M3 exit decision

**NOT READY to close all M3 exit gates yet.** The project owner reports the PostgreSQL-enabled full suite passed with no skips. The exact commit and PostgreSQL version were not included in that output, and actual symbolic-link regression execution on Linux or another symlink-capable platform remains outstanding. Python 3.10/3.11 were also not directly available for execution in this workspace.

## M4 — Planned, not implemented

The future direction is a controlled business intelligence query interface. Structured numeric questions should use constrained SQL over canonical data. Descriptive document questions may use retrieval. PostgreSQL remains the calculation/source-of-truth layer; model output must not become unrestricted SQL. Results should include traceable document and invoice references. No M4 application code is claimed.

## Current limitations and outstanding validation

- No OCR, hosted API, authentication service, tenant provisioning UI, frontend, dashboard, background queue or cloud storage.
- The CLI trusts the supplied tenant UUID; it does not establish identity. RLS is absent/not claimed.
- No production, high availability, SLO or horizontal scaling claim.
- PostgreSQL integration tests need a separate database whose name ends in `_test`; they were skipped in the validation record above.
- Actual symbolic-link regression cases need execution in a symlink-capable environment, such as Linux CI. No CI workflow/result is present in this repository.
- Gemini output quality depends on document quality and requires ground-truth evaluation.
