# Configuration and operations

## Environment files and loading

`.env.example` is a template. Copy it to `.env` and keep the resulting file local; `.gitignore` excludes `.env`. `app.config.Settings` loads environment variables and `.env` when a CLI process starts. Set values before starting a new command process to use changed settings.

| Variable | Purpose and use | Default in application | Notes |
| --- | --- | --- | --- |
| `GEMINI_API_KEY` | Credential for live M2/M3 Gemini extraction and opted-in evaluation. | Unset | Not needed for M1 or mocked tests. Keep secret. |
| `GEMINI_MODEL` | Gemini structured-output model name. | `gemini-3.8-flash` | `.env.example` follows this default. Availability depends on the Google project; choose a model that supports the required structured output. |
| `MAX_INPUT_CHARS` | Maximum prepared text length sent to the invoice extractor. | `500000` | Positive integer; M2 setting. |
| `VALIDATION_TOLERANCE` | Decimal tolerance for invoice reconciliation and evaluation comparisons. | `0.01` | Must be finite and non-negative. |
| `DATABASE_URL` | SQLAlchemy/psycopg connection URL for M3 and Alembic. | `postgresql+psycopg://app_user:password@localhost:5432/business_intelligence` | Replace with a least-privilege local role and database. The default is a development fallback, not a ready credential. |
| `STORAGE_ROOT` | Root directory for original M3 PDFs. | `./data/uploads` | Relative paths are resolved from the process working directory. Use a private writable location and back it up. |
| `MAX_UPLOAD_BYTES` | Hard upper bound for PDF uploads. | `20971520` (20 MiB) | Positive integer; checked by CLI/service before registration and storage. |
| `M3_TEST_DATABASE_URL` | Opt-in PostgreSQL integration test connection. | Unset | Read by PostgreSQL tests, not `Settings`. Its database name must end in `_test`. Alembic still reads `DATABASE_URL`, so point both variables to the same isolated test database. |

The source default for `GEMINI_MODEL` is `gemini-3.8-flash`; `.env.example` previously differed. The template now matches the code. This is an example/default, not a guarantee that every project has access to that model.

Example local configuration (replace placeholders before use):

```dotenv
GEMINI_API_KEY=replace_with_a_local_secret
GEMINI_MODEL=gemini-3.8-flash
MAX_INPUT_CHARS=500000
VALIDATION_TOLERANCE=0.01
DATABASE_URL=postgresql+psycopg://<user>:<password>@localhost:5432/business_intelligence
STORAGE_ROOT=./data/uploads
MAX_UPLOAD_BYTES=20971520
```

URL-encode reserved characters in database usernames/passwords when placing them in a connection URL. Do not paste real credentials into tracked files, command history or issue reports.

## M1 and M2 commands

M1 extraction uses selectable text only and does not call Gemini:

```powershell
& ".\.venv\Scripts\python.exe" -m app.main "samples\<invoice>.pdf"
& ".\.venv\Scripts\python.exe" -m app.main "samples\<invoice>.pdf" --output "extracted\invoice.json"
& ".\.venv\Scripts\python.exe" -m app.main "samples\<invoice>.pdf" --output "extracted\invoice.txt" --format text
```

M2 extraction can call Gemini and writes JSON:

```powershell
& ".\.venv\Scripts\python.exe" -m app.ai_main "samples\<invoice>.pdf" --output "extracted\invoice-result.json"
```

Do not send confidential invoice text to an external provider until approved and provider data handling, retention and pricing are reviewed.

## M3 database migrations

Inspect the configured URL before either command. `upgrade head` changes that database by applying Alembic migrations; `current` reports the revision:

```powershell
& ".\.venv\Scripts\python.exe" -m alembic upgrade head
& ".\.venv\Scripts\python.exe" -m alembic current
```

For PostgreSQL integration testing, set both `M3_TEST_DATABASE_URL` and `DATABASE_URL` to an isolated database ending in `_test` before running migrations. See [development and testing](development-and-testing.md). Never migrate the development database as part of test setup.

## M3 tenant and document operations

Create a tenant and retain the returned UUID:

```powershell
& ".\.venv\Scripts\python.exe" -m app.m3_cli tenant-create "Example Company" --slug example-company
```

Upload one approved PDF, retry a stored document, recover an interrupted attempt, or report storage inconsistencies:

```powershell
& ".\.venv\Scripts\python.exe" -m app.m3_cli upload <tenant-uuid> "samples\<invoice>.pdf"
& ".\.venv\Scripts\python.exe" -m app.m3_cli upload <tenant-uuid> "samples\<invoice>.pdf" --allow-duplicate
& ".\.venv\Scripts\python.exe" -m app.m3_cli retry <tenant-uuid> <document-uuid>
& ".\.venv\Scripts\python.exe" -m app.m3_cli retry <tenant-uuid> <document-uuid> --recover-interrupted
& ".\.venv\Scripts\python.exe" -m app.m3_cli audit-storage <tenant-uuid>
```

- Tenant UUIDs are operator-supplied context, not authenticated identity.
- Upload validates PDF bounds/signature/structure, computes a content hash and detects duplicates within that tenant. `--allow-duplicate` permits a separate document record for matching content.
- Selectable-text uploads can make a Gemini request. Textless PDFs can be retained for review without a model call.
- Retry is manual. Use `--recover-interrupted` only after confirming the earlier process has stopped; it closes the old running attempt before starting another.
- Storage audit reports missing and orphaned objects. It does not delete or repair files.
- Original PDFs remain available after processing failure. Initial storage/database failures use compensating cleanup where applicable; filesystem and PostgreSQL are not one atomic transaction.

## Evaluation operations

The inventory and dry run make no provider calls. A controlled extraction requires explicit `--api-call`:

```powershell
& ".\.venv\Scripts\python.exe" evaluation\inventory.py "C:\approved-data\invoices" --output evaluation\inventory.json
& ".\.venv\Scripts\python.exe" evaluation\evaluate.py evaluation\manifest.csv --limit 3 --output-dir evaluation\results
& ".\.venv\Scripts\python.exe" evaluation\evaluate.py evaluation\manifest.csv --api-call --limit 3 --skip-completed --ground-truth "C:\approved-data\labels.jsonl" --output-dir evaluation\results
```

Use approved input data, protect ground-truth labels and output artifacts, and consult the [evaluation guide](../evaluation/README.md) for manifest and metric details.

## Operational security and privacy

- Treat PDFs, extracted financial data, labels and evaluation results as confidential business data.
- Never commit `.env`, provider keys, database passwords, private invoices, ground-truth labels or sensitive evaluation output.
- Keep `STORAGE_ROOT` private and backed up; protect the PostgreSQL database separately.
- Use a least-privilege PostgreSQL role and keep development/test databases separate.
- The local CLI is not a production authentication boundary; RLS is not claimed.
- Link checks reject observed symlinks/junctions, but the repository does not claim protection against every concurrent filesystem race.
- There is no OCR. Scanned/image-only PDFs may reach `needs_review` with `needs_ocr` in M3.
- Do not expose extracted full-page text or secrets in logs or error messages.
- This repository has no production deployment, high availability or SLO claim.
