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

## Current workflow

```mermaid
flowchart LR
    PDF[Purchase invoice PDF] --> M1[PyMuPDF page text extraction]
    M1 --> M2[Gemini structured extraction]
    M2 --> Canon[Canonical Pydantic invoice]
    Canon --> Validate[Financial and evidence validation]
    Validate --> Service[M3 ingestion service]
    Service --> File[Local original PDF storage]
    Service --> DB[(PostgreSQL documents, attempts, invoices, items, taxes, findings)]
```

M1 can run without Gemini or PostgreSQL. M2 makes a provider request when invoked with a configured key. M3 needs PostgreSQL and local writable storage; processing selectable text can also make a Gemini request.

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
