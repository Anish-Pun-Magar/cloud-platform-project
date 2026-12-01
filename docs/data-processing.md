# Data processing

## Current dashboard cleaner

Dashboard uploads use `processing-engine/simple-cleaner/cleaner.py`. The API accepts CSV and JSON, checks admin authentication, and stores the generated files under `processing-engine/data/output/<job-id>/`.

The cleaner trims whitespace and invisible characters, turns common missing markers into blank cells, standardizes names and emails, converts clear dates to `YYYY-MM-DD`, tidies phone punctuation, and removes exact duplicates. IDs remain text. A duplicate key can be supplied when running the cleaner from the command line.

Rows with malformed columns, invalid email or phone values, ambiguous dates, or other uncertain values are put in `review.csv`. Removed duplicate rows are also listed there. These rows are left out of `cleaned.csv`. Missing fields stay blank; they are not fabricated.

Each processed upload creates three files:

- `cleaned.csv` — rows that passed the cleaner’s checks.
- `review.csv` — rows removed or needing a person to review, with a reason.
- `summary.txt` — a short processing summary.

JSON object and list inputs are supported by the standalone cleaner and the dashboard. Nested JSON objects are flattened into readable columns.

## Run the three class examples

From the project root in WSL:

```bash
source processing-engine/venv/bin/activate
python processing-engine/simple-cleaner/cleaner.py processing-engine/simple-cleaner/class-demo-inputs -o processing-engine/simple-cleaner/class-demo-output
```

## Earlier processor

`processing-engine/engine/processor.py` remains available as a CSV fallback. Set `DATASET_PROCESSOR=legacy` in `backend/.env` and restart the backend to select it. The default dashboard flow uses the simpler cleaner.