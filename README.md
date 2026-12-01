# Cloud Platform

A university group project with an admin dashboard for worker management and data preparation. The dashboard accepts CSV and JSON uploads and returns a cleaned dataset with review notes.

## Project structure

- `frontend/` — React dashboard, sign-in, upload, and result downloads.
- `backend/` — Node.js API, admin authentication, dataset routes, and worker-management routes.
- `processing-engine/simple-cleaner/` — current CSV/JSON cleaner and the three class demo inputs/outputs.
- `processing-engine/engine/processor.py` — earlier processor, available as a CSV fallback.
- `processing-engine/tests/` and `backend/test/` — processor and API checks.
- `docs/data-processing.md` — cleaning behavior and result files.

## How an upload works

1. The dashboard sends a CSV or JSON file to the authenticated backend.
2. The backend runs `processing-engine/simple-cleaner/cleaner.py`.
3. The cleaner stores each job under `processing-engine/data/output/<job-id>/`.
4. The dashboard shows the summary and authenticated download links.

Each upload returns three files:

- `cleaned.csv` — usable rows with common formatting cleaned.
- `review.csv` — removed duplicates and rows that need attention, with reasons.
- `summary.txt` — row counts, duplicates, missing cells, and review count.

Missing fields remain blank. The cleaner does not guess a real value for them. Ambiguous dates and invalid email/phone values stay in `review.csv` rather than `cleaned.csv`.

## Run locally in WSL

Requirements: Node.js, Python 3, and PostgreSQL for worker monitoring.

1. Install the project packages:

   ```bash
   npm install --prefix backend
   npm install --prefix frontend
   ```

2. Copy `backend/.env.example` to `backend/.env`. Set the admin token and PostgreSQL settings.
3. Create the Python environment and install the earlier processor’s dependencies:

   ```bash
   cd processing-engine
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   cd ..
   ```

4. Start the backend in one terminal:

   ```bash
   cd backend
   npm run dev
   ```

5. Start the frontend in another terminal:

   ```bash
   cd frontend
   npm run dev -- --host 0.0.0.0
   ```

Open the local address printed by Vite and sign in with the admin token from `backend/.env`.

## Run the class demo data

The three raw examples are in `processing-engine/simple-cleaner/class-demo-inputs/`. Their cleaned CSVs, review files, and summaries are in `processing-engine/simple-cleaner/class-demo-output/`.

To regenerate those outputs from the project root:

```bash
source processing-engine/venv/bin/activate
python processing-engine/simple-cleaner/cleaner.py processing-engine/simple-cleaner/class-demo-inputs -o processing-engine/simple-cleaner/class-demo-output
```

You can also upload any of the three raw CSVs through the dashboard.

## Checks

```bash
python -m unittest discover -s processing-engine/tests -v
npm test --prefix backend
npm run build --prefix frontend
npm run lint --prefix frontend
```