# Practice Desk: document intelligence for accounting firms

Practice Desk is a multi-tenant SaaS for accounting firms.

- **Tenants:** each firm is a tenant, and staff work in separate *client workspaces*.
- **Processing:** invoices, registrations and agreements (PDF/PNG/JPEG) are processed in the background into structured data, with each value tied to its page and region (provenance). Processing covers native text, OCR, line items, parties, reconciliation and warnings.
- **Chat:** users can ask questions of one client's documents. Every answer cites the page and region it came from, and it says **"Not found in the indexed documents."** when the evidence does not support an answer.

| | |
|---|---|
| **Live demo** | **https://63-32-255-114.sslip.io** (AWS EC2, eu-west-1; demo sign-in is shared with reviewers separately) |
| Design | [HLD/architecture.md](HLD/architecture.md) · [LLD/design.md](LLD/design.md) · [LLD/upload_to_search_sequence.mmd](LLD/upload_to_search_sequence.mmd) |
| Evaluation | [EVALUATION/evaluation_report.md](EVALUATION/evaluation_report.md) (real, observed results) |
| Status | [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) |
| API docs | `/api/docs` (OpenAPI) on a running instance |
| Source | https://github.com/Sanyamgoyal21/practice-desk-saas |

## Quick start (Docker)

```bash
cp .env.example .env          # then fill in POSTGRES_PASSWORD, JWT_SECRET (≥32 random chars), DEMO_PASSWORD
docker compose up --build     # → http://localhost:8000
```

`docker compose` starts three services:
- `db`: PostgreSQL 16.
- `api`: FastAPI. It runs the migrations, seeds the demo tenants if `SEED_DEMO=true`, and serves the SPA.
- `worker`: the background processor.

The OCR, embedding and reranker models are baked into the image at build time.

**Hosted Postgres (e.g. Supabase).** Put the transaction-pooler URL (:6543) in `DATABASE_URL` and the session-pooler URL (:5432) in `DIRECT_URL` (used for migrations), then run `docker compose up --build --no-deps api worker`. Supabase's `postgresql://…?pgbouncer=true` strings are accepted as-is.

**AWS (live demo):** one EC2 host with Docker Compose (api + worker + Caddy HTTPS), an Elastic IP (stable URL) and a separate, resizable EBS data volume. See [deploy/aws/](deploy/aws/) and [deploy/aws/grow-data-disk.md](deploy/aws/grow-data-disk.md).

**Single-container mode** (free-tier hosting): run the same image with these variables:
- `RUN_WORKER_IN_API=true`
- `DATABASE_URL=sqlite:////data/practice_desk.db`
- a persistent volume on `/data`

> Docker is not installed on the development machine, so the image was not built there. It is built and run with Docker Compose on the AWS host that serves the live demo ([deploy/aws/](deploy/aws/)), which uses the same Dockerfile.

## Local development (no Docker)

**Backend** (Python 3.12):

```bash
cd backend
python -m venv .venv && . .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env                               # SQLite + local files by default
python -c "from app.migrate import upgrade_db; upgrade_db()"
python -m scripts.seed_demo   # optional demo tenants; reads DEMO_PASSWORD from the env or .env (processes fixtures, ~4 min)
uvicorn app.main:app --reload --port 8000          # API
python -m app.worker                               # worker (separate terminal), or RUN_WORKER_IN_API=true
pytest -q                                          # 43 tests, ~2–3 min (runs the real pipeline)
```

Settings are read from the repo-root `.env` (shared with Docker) and then `backend/.env`. On Windows, set `DATA_DIR` to a short path outside synced folders (e.g. `C:/Users/<you>/AppData/Local/practice-desk-data`), because the stored file names can exceed the 260-character path limit in deep folders.

**Frontend** (Node 22):

```bash
cd frontend
npm ci
npm run dev        # http://localhost:5173 (proxies /api to :8000)
npm test           # vitest
npm run build      # dist/ — served by the API when FRONTEND_DIST is set
```

## Demo accounts

The seed script creates the accounts below. Every account has an ordinary role and ordinary client assignments; there is no authorization bypass. All accounts share the password you pass in `DEMO_PASSWORD` at seed time. **No password is committed to this repository.**

| Firm | Account | Role | Client access |
|---|---|---|---|
| Alder & Co (Demo Firm A) | owner@firm-a.example | owner | all |
| | admin@firm-a.example | admin | all (can simulate processing faults) |
| | accountant@firm-a.example | accountant | Juniper Transit, Intake Lab |
| | accountant2@firm-a.example | accountant | Meridian Venue Works |
| | unassigned@firm-a.example | accountant | none (shows 403 / empty lists) |
| | client.juniper@firm-a.example | client_user | Juniper Transit (read and chat only) |
| | client.meridian@firm-a.example | client_user | Meridian Venue Works |
| Birch Partners (Demo Firm B) | owner@firm-b.example | owner | Cedar Fulfilment |
| | accountant@firm-b.example | accountant | Cedar Fulfilment |
| | client.cedar@firm-b.example | client_user | Cedar Fulfilment |

Documents are uploaded through the normal intake service and processed by the real worker. No extraction output or answer is pre-computed or inserted. The fixtures in `fixtures/` are the fictional sample documents supplied with the assignment.

**Things to try:**
- **Cedar:** "What is the claim deadline for delayed temperature-controlled shipments?" The answer should be the 14-day Schedule C clause on p.13, which overrides the 30-day §1.2. The service notice says it does not change the deadline.
- **Juniper and Meridian:** ask "Who supplied the steel and what is their GSTIN?" in each workspace. Each gives a different answer. In Meridian, "Who manufactured the steel and what is the manufacturer's GSTIN?" returns the manufacturer and its own GSTIN, not the seller's.
- **Intake Lab:**
  - open the scanned and handwritten invoices in the extraction viewer to see OCR confidence, flagged handwriting and the total-mismatch warning;
  - the corrupted PDF shows **Failed** with a reason;
  - as admin, upload with "simulate transient failure" and watch the automatic retry.

## The web app

- **Landing page** (`/welcome`): what the product does, with a scroll-driven invoice showing read → extract → cite.
- **Sign in / Create account:** split layout with the brand panel beside the form.
- **Dashboard:** firm-wide stat cards with week-over-week trends, a documents-by-status chart, recent uploads with per-row actions (open extraction, viewer, original, ask, retry, delete) and an activity timeline.
- **Firm-wide pages** in the sidebar: Client Workspaces, Documents, AI Assistant, Processing Jobs (live queue with retry), Team & Access, Reports (14-day uploads, by type and by workspace, CSV export), Firm Settings, Help & Support, and a notifications bell.
  - Every list is computed on the server from the clients the signed-in user may access, so an accountant sees only their assigned workspaces.
- **Appearance settings**, iPhone-style:
  - Light, Dark or Automatic (follows the device);
  - eight accent colours;
  - a text-size slider.
  - Choices are saved in the browser.
- **Inside a workspace:** Overview, Documents, Upload, Processing, Ask (chat) and Members.
- **Page images** in the extraction viewer and citations are served as WebP (quality 85): about 75% smaller than PNG, with no visible difference.
  - Pages rendered before this change are converted on first view.

## Features at a glance

**Tenancy and access**
- Firm and client tenancy, with roles owner, admin, accountant and client_user.
- Email-bound invitations. Signing up always creates a new firm.

**Uploads and processing**
- Multi-file upload with validation: magic bytes, size, page and pixel limits, and a maximum of 50 PDFs per workspace.
- SHA-256 deduplication per workspace.
- Statuses QUEUED → PROCESSING → READY / FAILED, with the failed stage (extraction or indexing) and an error code.
- Durable DB job queue with leases, heartbeat, exponential backoff, per-firm fairness, crashed-worker recovery and safe manual retry.
- OCR with automatic rotation, deskew and contrast normalization. Handwritten or unreadable marks are kept as warnings with their location, never silently corrected.

**Extraction**
- Invoice fields, line items, tax and charges, and parties (seller, bill-to, manufacturer, GST registrant kept separate).
- Reconciliation of computed against printed totals.
- JSON and CSV export with provenance.

**Chat and search**
- Hybrid BM25 + dense retrieval with cross-encoder reranking over **READY documents of the selected client only**.
- Clause-level citations that open the page with the region highlighted, or the original file.
- Conflicting values are listed side by side, never merged.
- Precedence and override clauses are resolved, and statements in other documents that amend (or explicitly do not amend) a point are surfaced.
- Invoice summaries and "most recent / oldest invoice" questions, answered from extracted fields with a citation for every fact.
- Repeat-query cache scoped by firm and client, with TTL, a size bound and invalidation on every index change.

## Tools, models and APIs used (disclosure)

| Purpose | Tool |
|---|---|
| OCR | [RapidOCR](https://github.com/RapidAI/RapidOCR) 3.x with PaddleOCR PP-OCRv5 mobile models (ONNX, local CPU) |
| Embeddings | [fastembed](https://github.com/qdrant/fastembed) with `BAAI/bge-small-en-v1.5` (local) |
| Reranker | fastembed cross-encoder `Xenova/ms-marco-MiniLM-L-6-v2` (local) |
| PDF | PyMuPDF, pdfplumber; OpenCV and Pillow for image preprocessing |
| Backend | FastAPI, SQLAlchemy 2, Alembic, Pydantic, PyJWT, argon2-cffi, PostgreSQL / SQLite |
| Frontend | React 19, Vite, TypeScript, Tailwind CSS v4, TanStack Query, React Router, lucide-react, Vitest |
| Optional LLM | **Sarvam AI** chat completions (`sarvam-105b`, `LLM_PROVIDER=sarvam`) or Anthropic (`claude-opus-5-5`, `LLM_PROVIDER=anthropic`). Off when `LLM_PROVIDER=extractive`. When enabled, the LLM only rewords the answer from the already-selected, cited evidence: citations are validated, and any error, truncation or ungrounded output falls back to the extractive answer. Summaries and single-field answers are never reworded, so their reconciliation and review warnings are always shown. |
| Development assistance | This project was built with the help of Claude Code (Anthropic), an AI coding assistant. |

OCR, embedding and reranking always run inside the container. The only external call is the optional LLM wording step: when `LLM_PROVIDER=sarvam`, the question and the cited evidence excerpts (not whole documents) are sent to Sarvam AI.

## Security notes

- The firm comes from the signed token and client access is checked on the server for every request. Identifiers from other tenants return 404.
- The access token is kept in memory only. The refresh token is an httpOnly cookie, rotated on use, with reuse detection. Tokens are never sent in URLs.
- Uploaded content is treated as data: answers are rendered without HTML, and originals are served with `nosniff` and a sandbox CSP.
- Secrets are read only from the environment. Production refuses to start with a weak `JWT_SECRET`. `.env` is git-ignored.
