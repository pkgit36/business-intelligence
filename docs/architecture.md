# Architecture

## System context

The repository is a local modular monolith. Operators run Python CLIs against local PDFs, a configured Gemini model for extraction, PostgreSQL for M3 data, and a local filesystem directory for original PDFs.

```mermaid
flowchart LR
    Operator[Local operator] --> CLI[M1, M2 or M3 CLI]
    CLI --> Reader[PDF reader]
    Reader --> Extractor[Gemini invoice extractor]
    Extractor --> Canonical[Canonical invoice model]
    Canonical --> Validator[Invoice validator]
    Validator --> Service[Document service]
    Service --> Storage[Local document storage]
    Service --> Repos[Repositories]
    Repos --> DB[(PostgreSQL)]
    Extractor --> Gemini[Google Gemini API]
```

The M1 CLI uses the reader without the provider or database. M2 invokes the extraction and validation path directly. M3 invokes it from the ingestion service after registering a document and saving its source PDF.

## Ingestion flow

```mermaid
sequenceDiagram
    actor Operator
    participant CLI as m3_cli
    participant Service as DocumentService
    participant DB as PostgreSQL
    participant FS as LocalDocumentStorage
    participant PDF as PDF reader
    participant Gemini as Gemini adapter
    Operator->>CLI: upload tenant UUID and PDF path
    CLI->>Service: bounded PDF bytes
    Service->>PDF: validate PDF structure before registration
    Service->>DB: lock tenant and check content hash
    Service->>FS: save original under generated UUID key
    Service->>DB: register document and processing attempt
    Service->>PDF: extract page text for processing
    Service->>PDF: extract page text
    Service->>Gemini: request structured invoice (if text exists)
    Gemini-->>Service: provider-independent invoice result
    Service->>DB: persist invoice, line items, taxes and findings
    Service-->>CLI: status and document UUID
```

The service uses separate database work around the provider call; it does not keep a database transaction open while waiting for Gemini. Filesystem storage and PostgreSQL do not share an ACID transaction. If initial registration fails after a new file is saved, the service attempts compensating file cleanup. The report-only storage audit helps identify missing and orphaned objects. These measures do not make the two systems transactionally atomic or race-free.

## Components

| Component | Responsibility |
| --- | --- |
| `app/pdf_reader.py`, `app/main.py` | Open PDFs, extract selectable text page by page, classify textless documents, and write text or UTF-8 JSON. |
| `app/ai_main.py` | Coordinate M1 output, M2 invoice extraction, validation and result JSON. |
| `app/invoice_extractor.py` | Gemini SDK boundary, structured transport schema, request bounds and safe provider/response errors. |
| `app/invoice_schema.py` | Canonical Pydantic invoice, party, line-item, tax and evidence types, independent of Gemini SDK types. |
| `app/evidence.py`, `app/invoice_validator.py` | Evidence checks and deterministic financial/business validation findings. |
| `app/services/document_service.py` | M3 upload, duplicate detection, attempt lifecycle, processor invocation, retry/recovery and storage audit. |
| `app/services/invoice_persistence.py` | Map canonical invoice values into database invoice, item, tax and finding rows. |
| `app/storage/interface.py`, `app/storage/local.py` | Storage adapter contract and generated-key local PDF storage with path/link checks. |
| `app/repositories/` | Tenant-scoped tenant, document and invoice operations. |
| `app/db/` | SQLAlchemy models/session and Alembic migration environment. |
| `app/m3_cli.py` | Local tenant creation, PDF upload, manual retry/recovery and storage audit commands. |
| `evaluation/` | Local PDF inventory and controlled, explicitly opted-in invoice evaluation. |

## Extraction and validation model

M1 returns document filename, page count, number of pages with text, a status, and page-number/text pairs. Page numbers are 1-based. It reports `no_extractable_text` when all pages have no selectable text; it does not perform OCR.

M2 converts provider output into `InvoiceExtraction`. The canonical model represents parties, invoice dates and identifiers, currency, totals, line items, tax details, evidence snippets and missing or ambiguous fields. Monetary and quantity values use `Decimal`. The model forbids unknown fields and does not depend on provider transport classes. Validation reports findings without discarding the extracted values. Evidence snippets are field-specific and page-indexed. A parsed response is not proof of extraction accuracy; that requires manually reviewed labels.

The M3 `invoices.extraction_snapshot` is the normalized canonical invoice serialized from the Pydantic model. It is not a raw Gemini response. Full extracted page text is not stored as an M3 database field; canonical evidence snippets may retain short source excerpts.

## Persistence model

The Alembic migration creates `tenants`, `documents`, `invoices`, `invoice_line_items`, `invoice_tax_details`, `processing_attempts` and `validation_findings`. Identifiers are UUIDs. Invoice dates use `DATE`; financial values use `NUMERIC`; timestamps use timezone-aware columns where defined. Invoice and line/tax records retain `Decimal` precision.

Documents have a tenant owner, content hash, generated storage key and processing status. An invoice belongs to one document, and the model permits one current invoice per tenant/document. A retry replaces the current invoice header/items/taxes as a database unit while retaining processing-attempt and finding history. `needs_review` is a valid processing result for unresolved findings or textless input; it is distinct from a technical `failed` result.

Tenant protection has two application/database layers:

- Repository lookups and mutations scope by tenant UUID and object UUID.
- Composite tenant-aware foreign keys constrain document/invoice/attempt/item/tax/finding relationships in PostgreSQL.

This is not an authentication system. A UUID provided to `m3_cli` is trusted local operator input. The repository does not claim PostgreSQL row-level security (RLS).

## Local storage and trust boundaries

Stored PDFs use the generated key form `tenants/<tenant-uuid>/documents/<document-uuid>/source.pdf`; caller filenames do not determine the path. Storage enforces UUID inputs, the configured byte limit, a PDF signature, and exclusive creation to avoid overwriting an existing object. Path components and listed document entries are checked for symlinks and junctions before use; `list_document_ids()` rejects links at tenant, documents and document-entry levels. Python 3.12+ uses `Path.is_junction()`; on earlier Windows Python versions, the code also checks the filesystem reparse-point attribute from `lstat()`. This is path validation, not a guarantee against every concurrent filesystem race.

The local operator controls the process, environment, tenant UUID, database URL and storage root. Keep invoice files, extracted information, API credentials and database credentials within approved access boundaries. Gemini is an external service boundary: M2/M3 processing can send extracted PDF text to the configured model. M1 and the normal mocked unit-test path do not need a provider key.

## Retry and failure semantics

Each processing run is represented by a processing attempt. Failed attempts remain recorded. A manual retry creates a new attempt; a document still marked `processing` is rejected unless the operator explicitly requests `--recover-interrupted` after confirming the previous process stopped. Recovery closes the stale running attempt before starting another. Failed processing retains the source PDF. Same-tenant matching content returns the existing document unless `--allow-duplicate` is supplied; filename equality alone is not duplicate detection.

Storage audit reports missing source objects and orphaned stored objects for one tenant. It is non-destructive and does not repair or remove files.

## M4 boundary

M4 is not implemented. Its agreed direction is constrained SQL for structured questions, retrieval for descriptive document questions, and traceable invoice/document references. The model must not execute unrestricted SQL; PostgreSQL remains the calculation and structured-data source of truth.
