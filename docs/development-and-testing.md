# Development and testing

## Prerequisites

- Git.
- Python 3.10 or newer is the project minimum. The dependency file has no machine-readable `requires-python` field; the source syntax and pinned dependency set are the basis for this minimum. The current host has Python 3.14.6 and 3.9 installed, but no Python 3.10 or 3.11 interpreter for direct matrix testing.
- PostgreSQL for M3 persistence and opt-in integration tests. The repository does not declare a minimum server version.
- A Google AI Studio API key only for live M2 extraction or evaluation explicitly run with `--api-call`.
- A private, writable local directory for M3 PDF storage.

M1 and mocked unit tests do not need a Gemini API key or PostgreSQL. Installing dependencies may require access to the package index. Live Gemini requests need provider network access.

## Windows PowerShell setup

Run from the repository root:

```powershell
git clone https://github.com/pkgit36/business-intelligence.git
Set-Location business-intelligence

python --version
python -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

If activation is blocked by PowerShell execution policy, a process-scoped workaround is:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

Do not weaken the machine-wide policy. `.env` is ignored by Git; keep credentials and local configuration there and never commit it.

## POSIX setup

```bash
git clone https://github.com/pkgit36/business-intelligence.git
cd business-intelligence

python3 --version
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env
```

## Run the local workflows

Selectable-text PDF extraction (no Gemini request):

```powershell
& ".\.venv\Scripts\python.exe" -m app.main "samples\<invoice>.pdf"
& ".\.venv\Scripts\python.exe" -m app.main "samples\<invoice>.pdf" --output "extracted\invoice.json"
& ".\.venv\Scripts\python.exe" -m app.main "samples\<invoice>.pdf" --output "extracted\invoice.txt" --format text
```

M2 extraction can make a Gemini request and writes JSON to `extracted/<input-stem>.json` by default:

```powershell
& ".\.venv\Scripts\python.exe" -m app.ai_main "samples\<invoice>.pdf" --output "extracted\invoice-result.json"
```

Review provider terms and data handling before sending confidential invoices. The `app.main`, `app.ai_main`, `app.m3_cli`, and evaluation commands were checked against their current `--help` output/parser definitions. See [configuration and operations](configuration-and-operations.md) for the M3 commands.

## Test layers

### Full local suite

```powershell
& ".\.venv\Scripts\python.exe" -m pytest -q
```

This runs unit tests for PDF extraction, schema/validation, mocked invoice extraction, evaluation, storage, service behavior and repository tenant-context checks. PostgreSQL-marked tests skip unless `M3_TEST_DATABASE_URL` is configured. Tests use mocked provider responses; the normal suite does not make Gemini requests.

Storage regression tests can be run separately:

```powershell
& ".\.venv\Scripts\python.exe" -m pytest -q -rs tests/test_document_storage.py
```

The tests cover normal save/open/exists/list/delete behavior, generated keys, input checks, traversal, duplicate writes, and linked tenant/documents/document-entry paths. On Windows, symbolic-link creation can fail without the required privilege. The test helper then attempts a directory junction. A successful junction run validates junction rejection, not actual symbolic-link execution. Run these tests on Linux or another symlink-capable host to verify symbolic-link cases.

### PostgreSQL integration tests

Use a separately created, isolated PostgreSQL database whose name ends in `_test`, for example `business_intelligence_test`. Never aim either variable at the development database. The fixture connects using `M3_TEST_DATABASE_URL`, requires the database name to end in `_test`, and requires Alembic revision `20261229_0001`. Alembic reads `DATABASE_URL`, so set both variables to the same test URL before migrating and testing.

```powershell
$env:M3_TEST_DATABASE_URL = "postgresql+psycopg://test_user:password@localhost:5432/business_intelligence_test"
$env:DATABASE_URL = $env:M3_TEST_DATABASE_URL

& ".\.venv\Scripts\python.exe" -m alembic upgrade head
& ".\.venv\Scripts\python.exe" -m alembic current
& ".\.venv\Scripts\python.exe" -m pytest -q -m postgres
& ".\.venv\Scripts\python.exe" -m pytest -q -rs
```

`alembic upgrade head` changes the configured database. Check the URL before running it. The tests use transaction rollback for test data, but the migration itself remains applied to the test database. Use a dedicated PowerShell process for this workflow so process-scoped variables disappear when the process closes; do not blindly remove environment variables that were already set by your shell.

The repository has no PostgreSQL server version requirement recorded. No PostgreSQL integration result is claimed unless these tests are actually run against the isolated database.

### Clean environment

To check dependency installation in a separate environment:

```powershell
python -m venv .venv-clean
& ".\.venv-clean\Scripts\python.exe" -m pip install --upgrade pip
& ".\.venv-clean\Scripts\python.exe" -m pip install -r requirements.txt
& ".\.venv-clean\Scripts\python.exe" -m pytest -q
```

Dependency installation can access the package index. The mocked unit suite should not call Gemini; PostgreSQL cases need the separately configured test database. This procedure has not been recorded as a fresh clean-environment result for the current documentation revision.

## Current validation evidence

The latest Windows validation is recorded in [milestones](milestones.md). The current host ran Python 3.14.6 and exercised the legacy junction attribute fallback by forcing the newer `Path.is_junction()` check to return false. The PostgreSQL cases skipped because no isolated test URL was configured; actual symbolic-link cases still need a symlink-capable run. Do not infer a CI result: this repository has no checked-in CI workflow.
