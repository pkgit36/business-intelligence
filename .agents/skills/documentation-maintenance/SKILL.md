---
name: documentation-maintenance
description: Keep Business Intelligence Platform documentation accurate when implementation, architecture, schema, CLI, configuration, dependencies, tests, operations, security boundaries, evaluation, or milestone status changes. Invoke after relevant implementation changes and when reviewing or preparing a change for commit.
---

# Documentation maintenance

Use this workflow for documentation refreshes and for implementation changes that can make project documentation stale. Do not change runtime behavior merely to make documentation easier to write.

## Establish scope and evidence

1. Inspect `git status`, the relevant diff and base/current commit when available. Classify changed files by subsystem.
2. Read the changed implementation and related tests. Inspect configuration, migrations, dependency declarations, fixtures, CLI parser/help and evaluation scripts when relevant.
3. Map each changed behavior to the documents below. Identify stale or duplicated claims before editing; avoid unrelated prose churn.
4. Use this evidence order: executable code and current configuration; tests/fixtures; migrations/schema; actual CLI help and runtime output; dependencies and CI; existing docs; design notes (plans only).
5. Verify commands and state-changing effects before documenting them. If execution would mutate a database, contact a provider, or expose business data, verify statically or use an explicitly isolated safe target and say what was not run.

## Documentation map

| Change area | Update when affected |
| --- | --- |
| Product capability, user workflow, milestone status or limitations | `README.md`, `docs/milestones.md` |
| Module responsibility, data flow, persistence boundary or architecture | `docs/architecture.md`, and `docs/milestones.md` if scope/status changed |
| Models, relationships, constraints or migration | `docs/architecture.md`, `docs/milestones.md`, `docs/configuration-and-operations.md` |
| CLI name, argument, flag, output or exit behavior | `README.md` if it is a quick-start workflow; `docs/development-and-testing.md` and/or `docs/configuration-and-operations.md` |
| Settings, defaults, dependencies or supported runtime | `docs/development-and-testing.md`, `docs/configuration-and-operations.md`, and `.env.example` consistency |
| Storage, upload, retry, recovery, audit, tenant boundary, privacy or security | `docs/architecture.md`, `docs/configuration-and-operations.md`, `docs/milestones.md` |
| Tests, fixtures, markers, test database or CI | `docs/development-and-testing.md`, `docs/milestones.md` |
| Evaluation scripts, manifest, metrics, output or provider opt-in | `evaluation/README.md`, and root README only if user-visible scope changed |

Keep the root `README.md` a short entry point. The detailed responsibilities are:

- `docs/architecture.md`: current module boundaries, diagrams, data flow, canonical model, validation/evidence, persistence, tenancy, storage, failure/retry semantics and trust assumptions.
- `docs/milestones.md`: implemented versus planned scope, acceptance evidence, known limitations and dated validation records.
- `docs/development-and-testing.md`: setup, supported runtime/tooling, test layers, PostgreSQL integration setup, platform limitations and CI evidence.
- `docs/configuration-and-operations.md`: settings/defaults, migration effects, CLI operations, provider/API side effects, retry/recovery, audit and privacy cautions.
- `evaluation/README.md`: dataset inventory, manifest, dry run, controlled provider execution, output and metrics.

## Verify and write accurately

- Describe present behavior in present tense; label plans as planned. Do not infer implementation from a milestone document or commit message.
- Keep duplicated facts consistent: Python/PostgreSQL requirements, model setting, variable names/defaults, commands/flags, migrations, test safeguards, milestone status and limitations.
- Do not hard-code volatile test counts in the root README. If a dated evidence record is useful, include date, commit, platform, database version if tested, exact command, pass/fail/skip counts, and whether it was local or CI.
- Check relative links and fenced blocks. Match commands to CLI/parser definitions and settings to code and `.env.example`.
- Do not add a docs dependency unless clearly needed and approved. Use existing doc checks if present.
- Do not expose API keys, passwords, private paths/usernames, invoice text, tenant data or sensitive evaluation output.

## Project truths and security constraints

The repository is an early-stage local business document intelligence workflow focused on purchase-invoice PDFs:

- M1 extracts selectable text with PyMuPDF; it does not OCR.
- M2 uses Gemini for structured invoice extraction, then maps to a canonical Pydantic model with Decimal values, evidence and validation findings.
- M3 provides tenant-aware PostgreSQL persistence, local source PDF storage, processing attempts, manual retry/recovery and non-destructive storage audit.
- M4 is planned, not implemented. The future direction is constrained SQL for structured questions and retrieval for descriptive questions; never describe this as a current feature.

Preserve these boundaries unless code and tests change:

- No production/SaaS, hosted API, authentication service, RLS, RAG, vector DB, worker queue, OCR, or unrestricted model-generated SQL claim without direct evidence.
- A tenant UUID passed to the local CLI is trusted operator context, not proof of identity.
- PostgreSQL and the filesystem do not share an ACID transaction. Do not claim atomicity across them or race-free storage.
- Do not say storage is symlink-safe unless relevant operations and listing paths are checked and tests support the claim. Distinguish Windows junction evidence from actual symbolic-link runs.
- Do not say all tests pass or Gemini is never called without current test evidence for the described paths.
- Provider JSON success is not accuracy evidence; accuracy needs manually reviewed ground truth.

## Finish and report

Before completing:

1. Check the diff for scope, links, commands, settings, privacy and claim consistency.
2. Run existing documentation lint/link checks if any. Do not run destructive migration/provider commands to verify prose.
3. Report changed documents, source/tests/help output used as evidence, commands run, unverified claims and discovered mismatches. State explicitly if relevant documentation was intentionally unchanged and why.
4. Do not say documentation was updated when no documentation file changed. Do not leave known drift unreported.

No repository hook or CI workflow currently enforces this skill. It is not a background watcher; invocation depends on the coding agent loading and following `AGENTS.md` and discovering this Agent Skills directory.

## Small impact-map example

For a hypothetical new persisted document status, inspect the model/migration, service transitions and tests. Update `docs/architecture.md` for the status/data-flow semantics, `docs/milestones.md` for M3 scope and evidence, and `docs/configuration-and-operations.md` if an operator can observe or act on it. Update the root README only if the user-visible capability or limitations change. This example does not assert that a new status exists.
