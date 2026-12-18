# Practice Desk — Project Plan

## Goal
A multi-tenant document-intelligence SaaS for accounting practices: firms → client workspaces → documents
(PDF/PNG/JPEG) → background extraction (native text + OCR) → structured invoice data with provenance →
hybrid retrieval → evidence-backed chat with navigable citations.

## Key technical decisions (and why)

| Area | Decision | Why |
|---|---|---|
| API | FastAPI + Pydantic + SQLAlchemy 2 + Alembic | Typed contracts, OpenAPI for free, mature ORM/migrations |
| Database | PostgreSQL (Docker/prod), SQLite (local dev + tests) | Same models/migrations; tests need no external services |
| Job queue | **DB-backed durable queue** (`processing_jobs`, lease + attempts + backoff) instead of Celery/Redis | Job state *is* the queue — no dual-write between broker and DB, survives restarts, per-firm fair scheduling is a SQL query, one fewer service on free tier. Redis/Celery swap documented in HLD. |
| OCR | RapidOCR (PP-OCRv5 det + English rec, ONNX, CPU) behind an `OcrProvider` interface | pip-installable (no system Tesseract), gives line boxes + confidence, reads the fixture handwriting |
| Native PDF | PyMuPDF spans (text + bbox + font) | Exact coordinates for provenance; fast |
| Layout | One layout analyser over "segments" (native spans or OCR lines): rows → tables → column panels → paragraphs | Same structure-preserving logic for clean text, dense tables and scans |
| Embeddings | fastembed `BAAI/bge-small-en-v1.5` (ONNX, 384-d) behind `Embedder`; deterministic hashing embedder fallback | Free, CPU, no API key; tests run offline |
| Keyword search | BM25 over workspace-scoped chunks | Retrieval is always partitioned by client workspace (≤ 50 PDFs), so in-process BM25 is exact and cheap |
| Rerank | Cross-encoder (ms-marco MiniLM, ONNX) when available, lexical-coverage rerank otherwise | Clause-level precision for the 24-page agreement |
| Answering | Local extractive answerer (default) with optional Claude (`claude-opus-5-5`) re-wording of the cited evidence | Works with no paid key; LLM output is citation-validated and falls back to extractive |
| Cache | `retrieval_cache` table keyed by firm, client, normalized query, filters, index_version, model versions | Shared by API + worker, explicit invalidation on index bump, inspectable |
| Frontend | React + Vite + TS + Tailwind + TanStack Query + React Router + lucide | As requested; shadcn-style components hand-written (no CLI) |
| Viewer | Server-rendered page images with bbox overlays + "open original at page N" | Works identically for PDF/PNG/JPEG and rotated scans; bboxes align exactly |
| Deploy | docker-compose (postgres + api + worker); single-container mode for free hosting | Free-tier friendly |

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
10. Deployment: Dockerfiles, compose, single-container mode, seed ✔ (files written; not run locally: no Docker on dev machine; public deploy pending owner credentials)
