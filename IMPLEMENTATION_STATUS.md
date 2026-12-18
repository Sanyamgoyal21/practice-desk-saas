# Implementation Status

_Last updated: 2026-12-18_

## Summary

| Area | Status | Evidence |
|---|---|---|
| Backend foundation: config, models (22 tables), Alembic migration, auth, tenancy | Done | `tests/test_tenancy.py` (7 tests) |
| Firms, clients, memberships, invitations, roles | Done | test_09*, test_10*, manual API smoke |
| Upload, validation, storage, SHA-256 dedup, 50-PDF cap | Done | test_06, test_upload_validation |
| Durable job queue: leases, backoff, fairness, crash recovery, retry | Done | test_07, test_08*, `tests/test_queue.py` |
| Extraction: native text, OCR, layout, fields, line items, parties, reconciliation, warnings, provenance | Done | test_01, 01b, 02, 03 |
| JSON and CSV export with provenance | Done | `/documents/{id}/export`, `/clients/{id}/export` |
| Hybrid retrieval, rerank, clause-level citations | Done | test_04, 04b, 04c |
| No-answer gate, conflicts, precedence and amendment handling | Done | test_05, test_04 |
| Role-aware answers (seller / manufacturer / GST registrant) | Done | test_11 |
| Invoice summaries and "most recent / oldest invoice" selection | Done. Picked by printed invoice date, with upload time breaking ties. Every fact is an extracted field with its citation, and reconciliation and review warnings are included. Answers built from extracted fields are never sent to the LLM for rewording, so warnings cannot be dropped. | test_14, `test_structured_answers_are_not_reworded`; checked live |
| Repeat-query cache (scoped, TTL, bounded, invalidated) | Done | test_13, 13b |
| Optional LLM answer wording: **Sarvam AI** (`sarvam-105b`) or Claude; citation-validated, falls back to extractive | Implemented. Offline tests with mocked HTTP (`tests/test_llm.py`). Live check on 2026-12-18 against `sarvam-105b`: cited answers in 1–8 s, citations valid, the no-answer case stays extractive, and a repeat question was served from cache in 0.1 s. | `retrieval/llm.py` |
| Firm-wide endpoints for the dashboard: stats with week-over-week trends, documents across workspaces (status / search / client filter), activity with actor and client names | Done. Every result is limited to the clients the user may access; a `client_id` outside that scope returns an empty list. Counts use 2 aggregate queries and jobs are loaded in one batch (no N+1). | test_10c, `api/firms.py` |
| Page images as WebP (quality 85) | Done. About 75% smaller than PNG (live invoice page: 331 KB → 95 KB) with no visible difference (PSNR 42–46 dB). Older PNG renders are converted on first view. | test_02, `test_legacy_png_page_render_is_converted_to_webp`; checked live |
| Demo seed is idempotent | Done. Files already in a workspace (same SHA-256) are skipped, so restarts no longer log duplicate-upload events. | `scripts/seed_demo.py`; checked on the live host after redeploy |
| Hosted Postgres (Supabase) | Done: pooler URLs accepted as-is; migrations applied to the Supabase project (Postgres 17, 23 tables) | `DATABASE_URL` / `DIRECT_URL` |
| Frontend: all 25 pages wired to the real API | Done | `tsc` clean, `vite build` ok, vitest 2/2. The production build was served by the API and checked over HTTP (SPA routes, deep links, login, refresh, chat, page images). |
| UI redesign: dashboard, sidebar with firm-wide pages, notifications, restyled workspace / document / auth / chat pages | Done | Every page screenshotted in a headless browser, light and dark, locally and on the live site, with no browser errors |
| iPhone-style appearance settings: Light / Dark / Automatic, 8 accent colours, text size | Done. Saved in the browser and applied before the first render (no flash). | `lib/theme.tsx`, `/appearance` |
| Docker: multi-stage Dockerfile, compose (postgres + api + worker), single-container mode | Image built and running on the AWS host (Docker Compose: api, worker, Caddy). | `Dockerfile`, `docker-compose.yml` |
| HLD / LLD / EVALUATION / README | Done | folders at repo root |
| Public GitHub repo and live demo | Done: https://github.com/Sanyamgoyal21/practice-desk-saas · live at https://63-32-255-114.sslip.io (EC2 c7i-flex.large, eu-west-1, Supabase Postgres, Sarvam LLM). Checked over HTTPS: login, documents, page images, originals, chat in a real browser | `deploy/aws/` |

## The 25 pages

**Public**
1. Landing page (`/welcome`)
2. Login
3. Registration (supports invitation links)
4. Firm onboarding

**Firm-wide**

5. Dashboard (stat cards with trends, status chart, recent uploads with row actions, activity timeline)
6. Client workspace list (card grid with live counts)
7. Documents (all accessible workspaces; status filter and search)
8. AI Assistant (pick a workspace and ask)
9. Processing Jobs (active / failed / done, retry)
10. Team & Access (members, roles, invitations)
11. Reports (14-day uploads, by type, by workspace, CSV export)
12. Activity
13. Help & Support
14. Appearance
15. Firm settings
16. User profile

**Inside a workspace**

17. Client workspace overview
18. Client member management
19. Document upload (including admin fault simulation)
20. Processing status (with job events and retry)
21. Document library (filter, export, delete)
22. AI chat (client-scoped conversations, document filter, citations, cache badge)

**Documents**

23. Extraction viewer (fields, items, parties, warnings, page image with bbox focus)
24. PDF/page viewer (citation highlight, open original at page)
25. Citation / evidence viewer

## Test results

- Backend: **43 passed, 0 failed** (pytest; transcript in [EVALUATION/pytest_output.txt](EVALUATION/pytest_output.txt)).
- Frontend: **2 passed** (Vitest).

## Known limitations (honest list)

- **Handwriting.** Pen-ink detection keys on coloured ink. Handwriting in black ink that OCR cannot read is still caught by the "unread mark" detector, but it is not labelled as handwriting.
- **Answer engine.** The engine is extractive. Its question routing (role questions, field questions, clause questions) is based on patterns over general accounting vocabulary. It is tuned on the supplied fixtures and covered by generic tests (new vendors and invoices are used in tests 12 and 13), but unusual phrasings can fall back to clause search.
- **Search scale.** The per-workspace index is held in process memory, which is fine for ≤50 PDFs per workspace. Larger corpora should move to pgvector.
- **Page images on slow connections.** The demo host is in Ireland, and images can still take a few seconds to appear on slow links even after the WebP change. The server responds in about 1 s.
- **Old audit entries.** Duplicate-upload events logged by earlier seed runs remain in the activity history. Audit rows are never deleted.
- **File storage.** Storage is the local filesystem (a Docker volume). An S3-compatible backend would implement the same three methods of the `storage` interface.
