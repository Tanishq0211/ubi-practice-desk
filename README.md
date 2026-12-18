# Practice Desk

Practice Desk helps accountants review paperwork, verify invoice totals, and ask questions with source citations. An accounting practice manages access to client workspaces. Every document, job, search, conversation and evidence link is checked against that scope.

**Live reviewer demo** is available at [Practice Desk](https://ubi-practice-desk.vercel.app). A temporary reviewer account can be supplied privately. Vercel serves the frontend, Railway runs the API and worker, and Supabase provides PostgreSQL and private original-file storage. See the [deployment runbook](DEPLOYMENT.md).

![Document library, using synthetic records](frontend/screenshots/document-library.png)

![Cited answer and original evidence](frontend/screenshots/evidence-chat.png)

[Mobile screenshot](frontend/screenshots/mobile-evidence-chat.png)

## Run locally

The fastest path with Docker Desktop or Docker Engine is:

```sh
docker compose up --build -d
```

Open [Practice Desk](http://127.0.0.1:8000). Visit the [API explorer](http://127.0.0.1:8000/api/docs) or check [health](http://127.0.0.1:8000/healthz). Compose starts PostgreSQL, FastAPI with the production UI, and a worker. A PostgreSQL volume holds the state. The example database password in Compose is intended only for this loopback development setup.

For a native development run, install Node.js 22+, Python 3.12, `uv`, PostgreSQL 17+, and Tesseract with English language data. On Windows, supply `TESSERACT_CMD` if the binary is outside PATH. Copy `.env.example` to `.env` and update `DATABASE_URL` for your PostgreSQL instance. You can use `docker compose up -d postgres` to start just the database.

```sh
uv sync --locked
npm ci --prefix frontend
npm run build --prefix frontend
uv run python -m backend.db
uv run python -m uvicorn backend.app:app --port 8000 --no-access-log
```

Start the worker in a second shell:

```sh
uv run python -m backend.worker
```

To seed the public synthetic demo, point `DATABASE_URL` at that instance and run:

```sh
uv run python -m scripts.seed_demo
```

The seed runs through the document queue and creates seven random reviewer credentials under `.private/submission/`. Two practices, three workspaces and varied memberships demonstrate allowed and denied access. Use `--fixture-dir` with your own extracted candidate archive for a private run. The source repository excludes the supplied assignment, fixtures and private evaluation. The private evaluator can be kept alongside those inputs.

## Architecture and limits

- React, TypeScript and Vite provide the workspace dashboard, status polling, extraction inspector and split chat/evidence view. The same-origin frontend runs from FastAPI locally or Vercel externally.
- FastAPI with PostgreSQL implements authentication, workspace authorization, jobs and search. Local originals can live in PostgreSQL. Railway deployments use a server-only key and a private Supabase Storage bucket. The same immutable SHA-256 digest is used for workspace-local duplicate detection.
- The worker uses PyMuPDF for native geometry and Pillow/Tesseract for scanned content. Scan results include uncertainty and readable handwritten candidates with page evidence. An opt-in Gemini crop path is provided for approved material. No external inference is needed for the default demo.
- Uploads accept PDF, PNG and JPEG, up to 4 MiB per file, 50 PDFs and 30 images per workspace, 100 MiB per workspace, 60 pages per PDF by default and 20 megapixels per image. Batch upload sends one request per file. Readability errors become Failed validation records after signature-valid upload acknowledgement.
- Ranked search combines a PostgreSQL lexical index with structural reranking, explicit feature and role evidence, and narrow excerpts. Search returns only Ready evidence in the authorized client, supports a document filter, and abstains when a claim cannot be grounded. A bounded result cache keys by actor, role, workspace, normalized question, filter, retrieval version and index version.

See the [HLD](HLD/README.md), [LLD and JSON contract](LLD/README.md), [evaluation](evaluation/README.md) and [.env.example](.env.example). For a de-identified queue snapshot run `uv run python -m scripts.operational_snapshot`.

## Verify

Point `TEST_DATABASE_URL` at a PostgreSQL database that your test user may create schemas in. Workflow tests create and remove their own randomly named schemas. Without a test connection, the PostgreSQL workflow tests skip.

```sh
uv run ruff check backend scripts tests
uv run python -m pytest -q
npm run build --prefix frontend
```

With the API and worker running, from `frontend/`:

```sh
npx playwright install chromium
npm run test:browser
```

The package also accepts `PD_BROWSER_CHANNEL=chrome` and `PD_BROWSER_URL` for browser verification. See [the browser test](frontend/tests/practice-desk.spec.ts) for the synthetic workflow.

## Limitations and attribution

Image OCR is English-first. Complex borderless tables, unstructured invoices and heavily degraded or handwritten rows can require manual review. Supplier and agreement reasoning is conservative. Conversation history is stored, and each question is retrieved independently. Document retention/deletion, verified email invitations, automated object-orphan cleanup and production monitoring are follow-up features. Gemini is disabled in the hosted demo, which uses local CPU OCR.

OpenAI Codex assisted with implementation, tests, interface and documentation. Runtime dependencies include FastAPI, PostgreSQL, React, PyMuPDF/MuPDF, Pillow, Tesseract and optional Gemini API. Python and JavaScript dependencies are locked. Practice Desk is licensed under [GNU AGPL-3.0](LICENSE).
