# Simple data cleaner

This is the Python cleaner used by dashboard CSV and JSON uploads. It keeps the cleaning steps easy to follow and sends uncertain rows to `review.csv` rather than guessing.

## Cleaning steps

- Trim leading, trailing, repeated, and invisible spaces.
- Convert common missing markers (including `N/A`, `null`, `-`, and `unknown`) to blank cells.
- Standardize names and email casing.
- Convert clear dates to `YYYY-MM-DD`.
- Tidy phone punctuation while preserving digit groups and country prefixes.
- Keep ID-like columns as text.
- Remove exact duplicate rows, or duplicates by an optional key.
- Read CSV or JSON; flatten nested JSON objects into columns.

Ambiguous dates, invalid emails or phones, malformed rows, and duplicates are listed in `review.csv`. Missing fields remain blank. Each input produces `cleaned.csv`, `review.csv`, and `summary.txt`.

## Class examples

The raw CSV files are in `class-demo-inputs/`. Their checked results are in `class-demo-output/`.

From the project root in WSL:

```bash
source processing-engine/venv/bin/activate
python processing-engine/simple-cleaner/cleaner.py processing-engine/simple-cleaner/class-demo-inputs -o processing-engine/simple-cleaner/class-demo-output
```

Optional duplicate-key example:

```bash
python processing-engine/simple-cleaner/cleaner.py customers.csv -o output --key "Customer ID"
```

The earlier processor remains at `processing-engine/engine/processor.py` as a CSV fallback. The dashboard uses this cleaner by default.