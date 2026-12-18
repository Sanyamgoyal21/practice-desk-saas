# Implementation Status

_Last updated: 2026-12-18_

## Summary

| Area | Status | Evidence |
|---|---|---|
| Backend foundation: config, models (22 tables), Alembic migration, auth, tenancy | Done | `tests/test_tenancy.py` (6 tests) |
| Firms, clients, memberships, invitations, roles | Done | test_09*, test_10*, manual API smoke |
| Upload, validation, storage, SHA-256 dedup, 50-PDF cap | Done | test_06, test_upload_validation |
| Durable job queue: leases, backoff, fairness, crash recovery, retry | Done | test_07, test_08*, `tests/test_queue.py` |
| Extraction: native text, OCR, layout, fields, line items, parties, reconciliation, warnings, provenance | Done | test_01, 01b, 02, 03 |
| JSON and CSV export with provenance | Done | `/documents/{id}/export`, `/clients/{id}/export` |
| Hybrid retrieval, rerank, clause-level citations | Done | test_04, 04b, 04c |
| No-answer gate, conflicts, precedence and amendment handling | Done | test_05, test_04 |
| Role-aware answers (seller / manufacturer / GST registrant) | Done | test_11 |
| Repeat-query cache (scoped, TTL, bounded, invalidated) | Done | test_13, 13b |
| Optional LLM answer wording: **Sarvam AI** (`sarvam-105b`) or Claude; citation-validated, falls back to extractive | Implemented. Offline tests with mocked HTTP (`tests/test_llm.py`). Live check on 2026-12-18 against `sarvam-105b`: cited answers in 1–8 s, citations valid, the no-answer case stays extractive, and a repeat question was served from cache in 0.1 s. | `retrieval/llm.py` |
| Hosted Postgres (Supabase) | Done: pooler URLs accepted as-is; migrations applied to the Supabase project (Postgres 17, 23 tables) | `DATABASE_URL` / `DIRECT_URL` |
| Frontend: all 16 pages wired to the real API | Done | `tsc` clean, `vite build` ok, vitest 2/2. The production build was served by the API and checked over HTTP (SPA routes, deep links, login, refresh, chat, page images). |
| Docker: multi-stage Dockerfile, compose (postgres + api + worker), single-container mode | Image built and running on the AWS host (Docker Compose: api, worker, Caddy). | `Dockerfile`, `docker-compose.yml` |
| HLD / LLD / EVALUATION / README | Done | folders at repo root |
| Public GitHub repo and live demo | Done: https://github.com/Sanyamgoyal21/practice-desk-saas · live at https://63-32-255-114.sslip.io (EC2 c7i-flex.large, eu-west-1, Supabase Postgres, Sarvam LLM). Checked over HTTPS: login, documents, page images, originals, chat in a real browser | `deploy/aws/` |

## The 16 pages

1. Login
2. Registration (supports invitation links)
3. Firm onboarding
4. Dashboard
5. Client workspace list
6. Client workspace overview
7. Client member management
8. Document upload (including admin fault simulation)
9. Processing status (with job events and retry)
10. Document library (filter, export, delete)
11. Extraction viewer (fields, items, parties, warnings, page image with bbox focus)
12. PDF/page viewer (citation highlight, open original at page)
13. AI chat (client-scoped conversations, document filter, citations, cache badge)
14. Citation / evidence viewer
15. Firm settings (members, roles, invitations)
16. User profile

## Known limitations (honest list)

- **Handwriting.** Pen-ink detection keys on coloured ink. Handwriting in black ink that OCR cannot read is still caught by the "unread mark" detector, but it is not labelled as handwriting.
- **Answer engine.** The engine is extractive. Its question routing (role questions, field questions, clause questions) is based on patterns over general accounting vocabulary. It is tuned on the supplied fixtures and covered by generic tests (new vendors and invoices are used in tests 12 and 13), but unusual phrasings can fall back to clause search.
- **Search scale.** The per-workspace index is held in process memory, which is fine for ≤50 PDFs per workspace. Larger corpora should move to pgvector.
- **File storage.** Storage is the local filesystem (a Docker volume). An S3-compatible backend would implement the same three methods of the `storage` interface.
