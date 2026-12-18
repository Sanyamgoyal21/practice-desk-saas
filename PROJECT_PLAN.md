# Practice Desk — Project Plan

## Goal
A multi-tenant document-intelligence SaaS for accounting practices: firms → client workspaces → documents
(PDF/PNG/JPEG) → background extraction (native text + OCR) → structured invoice data with provenance →
hybrid retrieval → evidence-backed chat with navigable citations.

## Key technical decisions (and why)

| Area | Decision | Why |
|---|---|---|
| API | FastAPI + Pydantic + SQLAlchemy 2 + Alembic | Typed contracts, OpenAPI for free, mature ORM/migrations |
| Database | PostgreSQL (Docker/prod; Supabase for the live demo), SQLite (local dev + tests) | Same models/migrations; tests need no external services. Supabase pooler URLs are accepted as-is (`DATABASE_URL` for the app, `DIRECT_URL` for migrations) |
| Job queue | **DB-backed durable queue** (`processing_jobs`, lease + attempts + backoff) instead of Celery/Redis | Job state *is* the queue — no dual-write between broker and DB, survives restarts, per-firm fair scheduling is a SQL query, one fewer service on free tier. |
| OCR | RapidOCR (PP-OCRv5 det + English rec, ONNX, CPU) behind an `OcrProvider` interface | pip-installable (no system Tesseract), gives line boxes + confidence, reads the fixture handwriting |
| Native PDF | PyMuPDF spans (text + bbox + font) | Exact coordinates for provenance; fast |
| Layout | One layout analyser over "segments" (native spans or OCR lines): rows → tables → column panels → paragraphs | Same structure-preserving logic for clean text, dense tables and scans |
| Embeddings | fastembed `BAAI/bge-small-en-v1.5` (ONNX, 384-d) behind `Embedder`; deterministic hashing embedder fallback | Free, CPU, no API key; tests run offline |
| Keyword search | BM25 over workspace-scoped chunks | Retrieval is always partitioned by client workspace (≤ 50 PDFs), so in-process BM25 is exact and cheap |
| Rerank | Cross-encoder (ms-marco MiniLM, ONNX) when available, lexical-coverage rerank otherwise | Clause-level precision for the 24-page agreement |
| Answering | Local extractive answerer (default) with optional LLM re-wording of the cited evidence: Sarvam AI (`sarvam-105b`, used on the live demo) or Claude (`claude-opus-5-5`) | Works with no paid key; only the question and cited excerpts are sent; LLM output is citation-validated and falls back to extractive |
| Cache | `retrieval_cache` table keyed by firm, client, normalized query, filters, index_version, model versions and the answer writer (extractive / LLM) | Shared by API + worker, explicit invalidation on index bump, inspectable |
| Frontend | React + Vite + TS + Tailwind + TanStack Query + React Router + lucide | As requested; shadcn-style components hand-written (no CLI) |
| Firm-wide views | Dashboard, Documents, Processing Jobs, Reports and Activity backed by `/firms/stats`, `/firms/documents`, `/firms/activity`, all scoped by `accessible_client_ids` on the server | One overview across workspaces without trusting the browser for scope; a `client_id` filter can only narrow. Trends use 2 aggregate queries; jobs load in one batch (no N+1) |
| Theming | CSS variables for every colour; iPhone-style Appearance page (light / dark / automatic, 8 accents, text size) stored in `localStorage` and applied before first render | Every page follows the theme from one place; no server state or tenant data involved |
| Viewer | Server-rendered page images (WebP, quality 85) with bbox overlays + "open original at page N" | Works identically for PDF/PNG/JPEG and rotated scans; bboxes align exactly. WebP is ~75% smaller than PNG with no visible difference; older PNG renders convert on first view |
| Deploy | docker-compose (postgres + api + worker); single-container mode for free hosting. Live demo: AWS EC2 with Docker Compose (api + worker + Caddy HTTPS), Supabase Postgres, Elastic IP and a separate EBS data volume | Free-tier friendly; one image shared by api and worker; secrets only in the host's `.env` |

## Phases
1. Inspection & planning ✔
2. Backend foundation: config, models, migrations, auth, tenancy, firm/client APIs ✔
3. Document management: upload, storage, SHA-256 dedup, jobs, statuses ✔
4. Extraction pipeline: native text, OCR, layout/tables, invoice + party extraction, provenance, warnings ✔
5. Background processing: worker, leases, retries/backoff, fault injection, fairness ✔
6. Retrieval & chat: chunking, embeddings, BM25, fusion, rerank, answerer, citations, cache ✔
7. Frontend: all pages wired to real APIs ✔
8. Tests: security, dedup, status transitions, extraction, retrieval, recovery, cache ✔
9. Docs: HLD, LLD, evaluation, README ✔
10. Deployment: Dockerfiles, compose, single-container mode, seed ✔ (Docker is not installed on the dev machine; the image is built and run on the AWS host)
11. Hosted database and LLM: Supabase Postgres, Sarvam AI wording step with offline tests and a live check ✔
12. Public release: GitHub repo (https://github.com/Sanyamgoyal21/practice-desk-saas) and live demo at https://63-32-255-114.sslip.io (AWS EC2, eu-west-1) ✔
13. Product UI: landing page, dashboard redesign, firm-wide pages, notifications, iPhone-style appearance settings, restyle of every remaining page ✔
14. Polish: invoice summaries and "most recent invoice" questions; idempotent demo seed (no duplicate audit events on restart), WebP page images, firm-wide scope test (`test_10c`) ✔
15. Final docs: README, implementation status, evaluation (43 backend + 2 frontend tests passing), HLD, LLD and sequence diagram updated ✔
