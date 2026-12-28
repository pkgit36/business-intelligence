# Invoice evaluation workflow

This workflow inventories local PDFs and supports a tightly limited controlled extraction run.
It makes no API calls unless `--api-call` is explicitly supplied.

## 1. Inventory only

```powershell
& ".\.venv\Scripts\python.exe" evaluation\inventory.py "C:\path\to\invoice-dataset" --output evaluation\inventory.json
```

The inventory records filenames, stable IDs, file sizes, hashes, page counts, text status, textless and corrupt PDFs. It does not send document text to Gemini.

## 2. Create a manifest

Copy `manifest.example.csv` and add one approved local PDF per row:

```csv
document_id,pdf_path,ground_truth
invoice-001,C:\approved-data\invoice-001.pdf,C:\approved-data\labels.jsonl
```

Keep datasets, labels and generated results outside Git when confidential.

## 3. Dry run

```powershell
& ".\.venv\Scripts\python.exe" evaluation\evaluate.py evaluation\manifest.csv --limit 3 --output-dir evaluation\results
```

This creates local result placeholders and does not call Gemini.

## 4. Controlled API run

Obtain explicit permission before sending confidential invoices to the provider. Start with 2--3 approved, non-sensitive PDFs:

```powershell
& ".\.venv\Scripts\python.exe" evaluation\evaluate.py evaluation\manifest.csv --api-call --limit 3 --skip-completed --ground-truth C:\approved-data\labels.jsonl --output-dir evaluation\results
```

The script stops at the configured `--limit`; it does not process an entire dataset by default. `--skip-completed` avoids repeating documents.

## Evaluation metrics

When manually verified ground truth is supplied, the summary compares:

- Invoice number and invoice date
- Supplier and buyer names
- Currency and subtotal
- Tax total and discount
- Total amount
- Line description, quantity, unit price and line total

Text fields use normalised exact comparison. Money and quantity fields use Decimal comparisons with a configurable `0.01` tolerance. Evidence entries must support the specific extracted field value and are checked against the supplied source page. Line items are matched deterministically rather than by array position. The summary reports coverage, conditional accuracy, abstention rate, correct/incorrect attempted counts, completed/needs-review/failed/skipped/dry-run counts, average processing time, evidence support/correctness, and duplicate invoice numbers.

No accuracy values are treated as meaningful if ground truth is absent.

## Exit behavior

Per-document API failures are preserved in the summary and written as separate failed records. Invalid manifests, missing manifests or ground-truth files, invalid limits and output-directory setup failures return a non-zero process status. Errors are sanitised and never include API keys or raw invoice text.

## Ground truth

Manually verified labels can be JSONL or CSV keyed by `document_id`. Accuracy must be calculated against those labels; successful JSON parsing is not accuracy evidence.
