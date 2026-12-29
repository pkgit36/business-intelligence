# Business Intelligence Platform

## Overview

This is an early-stage business document intelligence platform. Today it focuses on extracting structured information from purchase-invoice PDFs, validating the extracted data, and persisting it in a tenant-aware PostgreSQL model. It is a local developer and operator workflow, not a deployed SaaS product or a general-purpose BI and natural-language analytics product.

## What the project does today

- Extract selectable PDF text page by page with PyMuPDF and report textless pages.
- Optionally use Gemini structured output to extract invoice fields into a provider-independent Pydantic model.
- Validate invoice values with `Decimal`, retain field evidence and report review findings.
- Inventory PDF datasets without provider calls and run dry or explicitly opted-in extraction evaluations.
- Ingest PDFs through a local M3 CLI, store originals under generated tenant/document UUID keys, and persist invoice data and processing history in PostgreSQL.
- Scope repository access by tenant, detect same-tenant duplicate file content, manually retry processing, recover interrupted attempts, and report storage inconsistencies.

## Architecture at a glance

The current implementation is a modular monolith. M1 and M2 are reusable extraction/validation modules; M3 coordinates file storage, processing attempts and PostgreSQL persistence. There is no separately deployed service boundary.

```mermaid
flowchart TB
    subgraph Input
        PDF[Purchase invoice PDF]
        CLI[M3 operator CLI]
    end

    subgraph Application["Python application — modular monolith"]
        ING[Document ingestion service]
        STORE[Local storage adapter]
        EXTRACT[M1: PyMuPDF text extraction]
        AI[M2: Gemini structured extraction]
        SCHEMA[Canonical Pydantic invoice model]
        VALIDATE[Evidence and financial validation]
        REPO[Tenant-scoped repositories]
    end

    subgraph Persistence
        FS[(Original PDF files)]
        PG[(PostgreSQL)]
    end

    PDF --> CLI --> ING
    ING --> STORE --> FS
    ING --> EXTRACT --> AI --> SCHEMA --> VALIDATE
    VALIDATE --> REPO --> PG
    ING --> PG
    PG --- T1[Tenants and documents]
    PG --- T2[Attempts and validation findings]
    PG --- T3[Invoices, line items and tax details]
```

### Main responsibilities

| Component | Responsibility | Boundary / rule |
| --- | --- | --- |
| M1 PDF extraction | Read selectable text page by page and expose metadata/textless pages | No OCR, Gemini, database or API dependency |
| M2 invoice extraction | Ask Gemini for structured invoice fields and parse the response into the canonical model | Provider output is not the database model; missing values must remain missing |
| Canonical schema and validation | Normalise types, preserve evidence, validate financial relationships and flag review items | Monetary values use `Decimal`; findings are not silently repaired |
| M3 ingestion service | Coordinate storage, processing attempts, extraction, validation and persistence | Do not hold a database transaction open during a Gemini request |
| Local storage adapter | Store the original PDF using generated tenant/document UUID paths | Never accept a caller-supplied filesystem path as a storage key |
| PostgreSQL repositories | Persist and retrieve tenant-scoped records | Every tenant-owned access must be scoped by trusted `tenant_id`; composite constraints reinforce relationships |

### Data model

M3 currently persists these main entities:

- `tenants`: tenant/account boundary.
- `documents`: uploaded source document, checksum, storage key and processing status.
- `processing_attempts`: individual processing/retry history.
- `invoices`: canonical invoice header and extraction snapshot.
- `invoice_line_items`: invoice item rows.
- `invoice_tax_details`: invoice tax rows.
- `validation_findings`: warnings/errors requiring review.

The invoice is linked to its source document and tenant. Child records are tenant-scoped and use database constraints to prevent cross-tenant associations. The extraction snapshot is the normalised application representation; it should not be described as the untouched raw Gemini response. PostgreSQL is the persistence source of truth for structured invoice data. The original PDF remains in local file storage.

## End-to-end flows

### 1. M1 — extract PDF text

1. Provide a local PDF path to the M1 CLI.
2. PyMuPDF opens the PDF and reads each page.
3. The extractor records page-level text and relevant document metadata.
4. Pages with no selectable text are reported; the current milestone does not OCR them.
5. The result is written as text or JSON for inspection.

M1 can run without Gemini or PostgreSQL.

### 2. M2 — extract and validate invoice fields

1. M1 extracts selectable text.
2. The M2 extraction layer sends the relevant text to Gemini when provider credentials are configured.
3. The provider response is parsed into the canonical Pydantic invoice schema.
4. Monetary and quantity values are normalised using decimal types.
5. Evidence is associated with extracted fields where available.
6. Business and financial validation produces findings such as missing or inconsistent fields.
7. The result is returned for review; uncertain or absent values are not invented.

M2 is an extraction and validation step, not a persistence layer. Provider calls have cost and data-handling implications; use only approved documents and credentials.

### 3. M3 — ingest a purchase invoice

```mermaid
sequenceDiagram
    actor Operator
    participant CLI as M3 CLI
    participant Service as Ingestion service
    participant Storage as Local storage
    participant DB as PostgreSQL
    participant M1 as PDF extractor
    participant M2 as Gemini extraction + validation

    Operator->>CLI: upload tenant UUID + PDF path
    CLI->>Service: ingest trusted tenant + file
    Service->>Service: validate input and calculate checksum
    Service->>DB: check same-tenant duplicate
    alt duplicate and duplicates not allowed
        DB-->>Service: existing document found
        Service-->>CLI: duplicate result
    else new or explicitly allowed duplicate
        Service->>Storage: save original under generated key
        Storage-->>Service: storage key
        Service->>DB: create document + processing attempt
        Service->>M1: extract selectable text
        M1-->>Service: page text + metadata
        Service->>M2: extract canonical invoice
        Note over Service,M2: Provider call occurs outside an open DB transaction
        M2-->>Service: invoice + evidence + findings
        Service->>DB: persist invoice, items, taxes, findings and final statuses atomically
        DB-->>Service: persisted identifiers/status
        Service-->>CLI: document ID, invoice ID and status
    end
```

Operationally:

1. The operator supplies a tenant UUID and PDF path to the local CLI. This UUID is trusted operator context, not user authentication.
2. The service validates the PDF input and computes a content checksum.
3. Duplicate detection is tenant-scoped. Duplicate handling follows the CLI option/policy; it must not be mistaken for a global cross-tenant lookup.
4. The original PDF is stored under a generated tenant/document UUID key.
5. The document and processing attempt are recorded.
6. M1 extracts text; M2 extracts and validates the invoice.
7. The service maps the canonical invoice into PostgreSQL records.
8. Invoice header, line items, tax details, validation findings and terminal processing/document statuses are persisted in a database transaction.
9. The CLI reports identifiers and the resulting status. A status such as `needs_review` can be a successful processing outcome when validation finds missing or ambiguous business data.

### 4. Retry and recovery

- A retry creates a new processing attempt; it should not erase the historical attempt.
- Provider processing is performed outside the database transaction.
- A provider or extraction failure should leave the original PDF available for a later retry and record a meaningful failed attempt/error state.
- Recovery of interrupted processing is an operator workflow, not a distributed job queue.
- Storage audit compares database references with local stored files and reports inconsistencies; it does not provide a cross-system ACID transaction.

### 5. Tenant isolation model

- Tenant scope is passed into repository/service operations from trusted application context.
- Reads, updates and deletes of tenant-owned records must include the tenant ID.
- Composite foreign keys constrain tenant/document/invoice relationships.
- Generated storage keys include tenant and document UUIDs; storage path resolution rejects symlinks/junctions in the checked path ancestry.
- The local CLI does not authenticate users. A future API must derive tenant scope from an authenticated principal rather than trusting a tenant ID supplied in an arbitrary request body.
- PostgreSQL Row-Level Security (RLS) is not currently claimed as enabled.

## M4 target direction — not implemented

M4 is intended to add a controlled business-question interface. The proposed division of responsibility is:

- Use the LLM to interpret a question and map it to a small, explicitly supported query intent.
- Use allow-listed, parameterised SQL for structured facts and numeric calculations (for example totals, counts, supplier spend and date ranges).
- Use document retrieval for descriptive questions that require reading invoice text or supporting document context.
- Keep PostgreSQL as the source of truth for structured calculations.
- Enforce tenant scope in every query and retrieval operation.
- Return traceable invoice/document references with answers.
- Do not execute unrestricted SQL generated by the model.

This is a design direction only. M4 API, UI, retrieval index, query catalogue and execution controls are not implemented in the current repository.

## Current status

| Milestone | Status | Scope |
| --- | --- | --- |
| M1 | Implemented | Selectable-text PDF extraction and JSON/text output |
| M2 | Implemented | Gemini invoice extraction, canonical schema, evidence, validation and evaluation tooling |
| M3 | Implemented in the repository | Tenant-aware PostgreSQL persistence, local storage, ingestion, retries, recovery and audit |
| M4 | Planned; not implemented | Controlled business intelligence query interface |

M3 storage link regressions ran on Windows using directory junctions because this host refused symbolic-link creation. A Linux run of the symbolic-link cases and PostgreSQL integration validation are still outstanding. See [milestone evidence and limitations](docs/milestones.md).

## Technology stack

Python 3.10 or newer, PyMuPDF, Pydantic, Google GenAI SDK, SQLAlchemy, psycopg, PostgreSQL, Alembic and pytest. The repository does not declare a minimum PostgreSQL server version; use a supported local PostgreSQL installation compatible with the migrations and psycopg.

## Quick start

From PowerShell at the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Extract selectable text from an approved local PDF:

```powershell
& ".\.venv\Scripts\python.exe" -m app.main "samples\<invoice>.pdf" --output "extracted\invoice.json"
```

The M1 CLI has no provider call. M2 and M3 invoice processing can send extracted text to Gemini; review provider data handling and configure `GEMINI_API_KEY` before using them. See [development and testing](docs/development-and-testing.md) and [configuration and operations](docs/configuration-and-operations.md).

## Run tests

```powershell
& ".\.venv\Scripts\python.exe" -m pytest -q
```

PostgreSQL integration tests require the separate test database described in [development and testing](docs/development-and-testing.md). The default suite does not run those tests without `M3_TEST_DATABASE_URL`.

## Repository structure

```text
app/          M1, M2 and M3 application modules
evaluation/   PDF inventory and controlled evaluation tools
tests/        Unit and opt-in PostgreSQL integration tests
docs/         Architecture, milestones, development and operations guides
```

## Current limitations

- No OCR, general document classification, hosted API, user authentication, frontend or dashboard.
- The tenant UUID supplied to the local CLI is trusted operator context, not an authentication boundary. PostgreSQL RLS is not claimed.
- No M4 question-answering, RAG, vector database, unrestricted model-generated SQL, worker queue or cloud storage.
- PDF layout and reading order can be imperfect, especially for tables and multi-column pages. Extraction quality needs manually reviewed ground truth.
- No production deployment, availability, SLO or horizontal scaling claim.

## Documentation

- [Architecture](docs/architecture.md)
- [Milestones and validation](docs/milestones.md)
- [Development and testing](docs/development-and-testing.md)
- [Configuration and operations](docs/configuration-and-operations.md)
- [Invoice evaluation workflow](evaluation/README.md)

## Roadmap

M4 is planned. The current direction is constrained SQL for structured business questions and retrieval for descriptive document questions, with PostgreSQL as the calculation source of truth and traceable document references. No M4 capability is implemented by this repository yet.
