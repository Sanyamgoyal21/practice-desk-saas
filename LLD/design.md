# Practice Desk — Low-Level Design

The code lives in `backend/app`. This document covers the parts that matter for correctness, isolation and provenance.

## 1. Data model

There are 22 tables. All IDs are UUID4 strings. Every tenant-owned table has `firm_id` and every client-owned table also has `client_id`. These columns are denormalized on purpose, so that every query can filter by tenant without a join. The schema migration is `backend/alembic/versions/0001_initial_schema.py`.

| Table | Purpose / key columns |
|---|---|
| `users` | email (unique), argon2 `password_hash`, `is_active` |
| `firms` | name, `created_by` |
| `firm_memberships` | (firm_id, user_id) unique, `role` ∈ owner/admin/accountant/client_user |
| `invitations` | firm_id, email, role, client_ids, `token_hash` (sha256), expires_at, accepted_at |
| `refresh_tokens` | user_id, firm_id, `token_hash`, expires_at, `revoked_at` (rotation and reuse detection) |
| `clients` | firm_id, name, **`index_version`** (bumped on every publish or delete) |
| `client_memberships` | (client_id, user_id) unique: assignment of accountants and client users |
| `documents` | firm_id, client_id, filename, mime, **`sha256`** (unique per client), size, page_count, `status`, doc_type, `failed_stage`, `error_code`, `error_message`, OCR stats, `storage_path` (immutable original, `firm/client/sha256.ext`, derived server-side) |
| `processing_jobs` | document_id (1:1), firm_id, `status` (queued/running/succeeded/failed), `stage` (extract/index), attempts, max_attempts, `run_after`, `lease_owner`, `lease_expires_at`, `fault_injection`, last_error |
| `job_events` | job_id, stage, event (claimed, stage_completed, retry_scheduled, lease_expired_requeued, failed, succeeded …), attempt, message |
| `document_pages` | document_id, page_no, width, height, `method` (native/ocr), `text`, `ocr_confidence`, render key (the file is `DATA_DIR/pages/<document_id>/<page>.webp`, located from the server's own `DATA_DIR`, never from the stored path), lines JSON (text + normalized bbox + confidence) |
| `extracted_fields` | group, name, value, numeric_value, page, bbox, confidence, method (native/ocr/derived) |
| `extracted_line_items` | row_index, description, hsn, quantity, unit, unit_price, amount, page, bbox, confidence, needs_review |
| `extracted_tables` | page, header, rows JSON |
| `extraction_warnings` | code (total_mismatch, handwritten_note, low_confidence, illegible_mark, …), severity, page, bbox, anchor_text, message |
| `document_parties` | role (seller/bill_to/ship_to/manufacturer/gst_registrant), name, normalized name, gstin, address, page, bbox |
| `document_chunks` | chunk_index, chunk_type (clause/paragraph/table/kv), page, `section_path`, text, search_text, bbox, **embedding** (float32 bytes), embedding_model |
| `conversations` | firm_id, client_id, user_id (private to the user), title |
| `messages` | conversation_id, role, content, meta JSON (status, gate, cache, timings, path) |
| `citations` | message_id, rank, document_id, page, bbox, quote, section_path, chunk_id |
| `audit_logs` | firm_id, client_id, user_id, action, target, details (IDs only, no document text) |
| `retrieval_cache` | key (sha256), firm_id, client_id, index_version, payload JSON, expires_at, hits |

## 2. API contracts

All routes are under `/api`. Interactive docs are at `/api/docs`. Errors use the shape `{"detail": "..."}`, or `{"detail": {"code": ..., "message": ...}}` for upload rejections.

| Method & path | Who | Notes |
|---|---|---|
| POST `/auth/register` | public | Always creates a **new** firm. If an `invite_token` is given, joins only that invitation's firm, and only when the email matches. |
| POST `/auth/login`, `/auth/refresh`, `/auth/logout` | public / cookie | Login returns `{access_token, user, active_firm, firms}`. The refresh cookie is `pd_refresh` (httpOnly, path `/api/auth`). |
| POST `/auth/switch-firm` · GET `/auth/me` | auth | Switching firm requires a membership; otherwise 404. |
| POST `/auth/accept-invitation` | auth | Email-bound. |
| GET/PATCH `/firms/current` | member / admin | |
| GET `/firms/stats` | member (scoped) | `{clients, documents, by_status, recent_uploads, trend}`. `trend` holds this week's and last week's counts of new workspaces, READY, FAILED and uploads (`*_7d`, `*_prev_7d`), from real timestamps. |
| GET `/firms/documents?status=A,B&q=&client_id=&limit=` | member (scoped) | Documents across all accessible workspaces, newest first, with `client_name`, `job_stage`, `job_status`, `job_attempts`. `limit` is clamped to 1–500. A `client_id` outside the caller's scope returns `[]`. |
| GET `/firms/activity?limit=` | member (scoped) | Audit entries with `actor_name` and `client_name`. Admins see the whole firm; others see only entries for their assigned clients. `limit` ≤ 100. |
| GET/POST `/firms/invitations` · GET/PATCH/DELETE `/firms/members/{id}` | admin | The last owner cannot be demoted or removed. |
| GET/POST `/clients` · GET/PATCH `/clients/{id}` · GET `/clients/{id}/activity` | member (scoped) / admin | The list shows only assigned clients for accountants and client users. |
| GET/POST `/clients/{id}/members` · DELETE `/clients/{id}/members/{uid}` | admin | |
| POST `/clients/{id}/documents` (multipart `files[]`) | staff | Returns 202 with a result per file: `{accepted, duplicate, document_id, status, error_code}`. Admins may pass `simulate` (demo fault injection) when it is enabled. |
| GET `/clients/{id}/documents` · GET `/documents/{id}` · GET `/documents/{id}/status` | member | Status includes the job and its events. |
| POST `/documents/{id}/retry` | staff | Only for FAILED documents; otherwise 409. |
| DELETE `/documents/{id}` | admin | Deletes the document, its derived rows, its page renders and its stored original (stored under the key `firm/client/sha256`, so no other workspace shares it). Bumps `index_version` and invalidates the cache. |
| GET `/documents/{id}/extraction` · `/export` · GET `/clients/{id}/export?format=json\|csv` | member | Export schema `practice-desk.extraction/v1`. Every value carries `{document, page, bbox, method, confidence}`. |
| GET `/documents/{id}/pages/{n}/image` · `/original` | member | Authorization header only (no URL tokens). Responses are served with `nosniff` and a sandbox CSP. Page images are `image/webp` with `Cache-Control: private, max-age=3600`. |
| POST `/clients/{id}/chat` `{question, conversation_id?, document_ids?}` | member | A foreign `conversation_id` or `document_ids` gives 404. |
| GET `/clients/{id}/conversations` · GET/DELETE `/conversations/{id}` | owner of conversation | |
| GET `/citations/{id}` | member | Access is re-checked through the conversation's client. |
| POST `/clients/{id}/search` `{query, top_k?, document_ids?}` | member | Raw clause-level hits, cached. |

## 3. Authorization algorithm

The authorization logic is in `deps.py`.

1. Read `Authorization: Bearer <jwt>` (HS256, ≥32-byte secret, `exp`). The JWT holds `sub` (user) and `fid` (active firm).
2. Load the `FirmMembership(firm_id=fid, user_id=sub)`. If it is missing, return 401/403. The role comes from **the DB**, not from the token.
3. For a client-scoped route, `require_client(client_id)` loads the client with `WHERE id = :id AND firm_id = :fid`. If the client is not found, return **404**, so a foreign client looks like a missing one.
   - Admins and owners may access every client in their firm.
   - Accountants and client users need a `ClientMembership`; otherwise they get **403**.
4. A document-scoped route loads the document, then applies the same client check to `document.client_id`.
5. A citation or conversation route loads the parent conversation, checks that the user owns it, then applies the client check.
6. A firm-wide route (`/firms/stats`, `/firms/documents`, `/firms/activity`) first computes `accessible_client_ids(db, ctx)`: all clients of the firm for owners and admins, otherwise the user's `ClientMembership` rows in that firm. Every query is filtered by `firm_id` **and** that list. An optional `client_id` is intersected with the list, so it can narrow the scope but never widen it (covered by `test_10c`).

## 4. Processing pipeline

`worker/runner.py` and `pipeline/*` implement the pipeline.

**Extract stage** (`run_extract`). Any partial output from an earlier attempt is cleared first, which makes the stage idempotent.

1. **Read** (`reader.py`). PyMuPDF opens the PDF. An encrypted, corrupt or zero-page file raises a permanent `ExtractionError("unreadable_pdf")`. A page with ≥25 characters of native text is used as-is: words become lines, each with a bbox normalized to [0,1]. Every other page is rendered at 150 dpi and passed to OCR.
2. **OCR** (`ocr.py`). RapidOCR PP-OCRv5 runs with:
   - automatic rotation: the best of 0/90/180/270° plus small-angle deskew;
   - contrast normalization for faint scans.

   It also detects pen-ink lines (coloured strokes) and *unread marks*. Lines below `OCR_LOW_CONFIDENCE` become `low_confidence` warnings. Ink regions that OCR could not read become `illegible_mark` / `handwritten_note` warnings with a bbox. Ambiguous values are **flagged, never silently corrected**.
3. **Layout and structure** (`layout.py`, `structure.py`):
   - Line grouping, column and table detection, heading and section numbering (`13. Schedule C … > 13.2 …`).
   - Classification of the document type (invoice/credit_note/register/gst_registration/agreement/notice/other) from content cues.
   - Label/value fields (invoice number, date, PO, currency, totals, tax, charges). Line-item tables become rows carrying the page and bbox.
   - Party blocks. The heading or label decides the role (seller "From/Sold by", bill-to, ship-to, "Manufactured by", GST registrant), and each block's GSTIN is attached *only to that block*.
4. **Reconciliation.** The sum of the line items is compared with the stated subtotal and total, and the counts of stated and extracted rows are compared. A mismatch is stored as a `total_mismatch` warning plus a `reconciliation/summary` field. The displayed values are kept exactly as printed.
5. **Chunking** (`chunking.py`). Clause- and paragraph-level chunks keep their section path and page. Tables are split into groups of 12 rows with the header repeated. Duplicate text is removed.

6. **View renders** (`reader._save_view_image`). Each page is also rendered at 110 dpi for the viewer, downscaled so the longest side is ≤ 1,500 px, and written as WebP at quality 85 (`VIEW_WEBP_QUALITY`). A failed write raises an error instead of leaving a missing image. The image endpoint serves `<page>.webp`; if only a legacy `<page>.png` exists, it converts it once (written to a temp file, then renamed), deletes the PNG and serves the WebP. If conversion fails, the PNG is still served.

**Index stage** (`run_index`):
- Chunks are embedded in batches of 32, and progress is committed after each batch. Rows are *updated in place*, so a retry overwrites them and never duplicates.
- **Atomic publish:** `status=READY` and `clients.index_version += 1` happen in the same transaction. Then `after_publish` invalidates the client's cache.

## 5. Job states, retry and deduplication

```
upload ──► documents.status=QUEUED, job.status=queued, stage=extract
claim  ──► PROCESSING / running (lease = now + JOB_LEASE_SECONDS, heartbeat extends)
extract ok ──► stage=index (event stage_completed)
index ok   ──► READY / succeeded (event succeeded)
TransientError ──► attempts < max ? queued, run_after = now + base·2^(n-1) (retry_scheduled)
                                  : FAILED / failed, error_code=retries_exhausted, failed_stage=<stage>
ExtractionError (permanent) ──► FAILED immediately, failed_stage=extraction, error_code=<code>
lease expired (crash) ──► queued again (lease_expired_requeued) or FAILED if attempts exhausted
manual retry (FAILED only) ──► queued from failed stage, attempts reset
```

**Deduplication.** `UNIQUE(client_id, sha256)`. A file uploaded again into the same workspace, including twice within one batch, returns the existing document. The same bytes in another firm or client become an independent record.

**Fairness.** `claim_next` skips firms that already have `MAX_RUNNING_JOBS_PER_FIRM` running jobs. It orders the remaining candidates by that firm's running count, then by age.

## 6. Retrieval and answering

The code is in `retrieval/search.py` and `retrieval/answer.py`.

1. **Candidate set.** Only chunks of `READY` documents with `firm_id = :fid AND client_id = :cid`, optionally narrowed by a validated `document_ids` filter. Documents that are still processing are counted and reported (`pending_documents`, `pending_note`), never searched.
2. **Hybrid search.** BM25 over stemmed tokens and cosine similarity over bge-small vectors are fused with Reciprocal Rank Fusion. The cross-encoder then reranks the top candidates.
3. **Answer paths**, tried in this order:
   - **Role questions** ("who supplied/manufactured X", "GSTIN of …"). Documents are matched on how strongly their line items and headings match the subject. The answer comes from the `document_parties` row with the requested role. A manufacturer's GSTIN is taken only from a GST registration of the same entity, or from a block where the same entity is the seller. If seller and manufacturer differ, a note says so.
   - **Invoice field questions** (total, date, PO, row count, …) use `extracted_fields` and line items. A missing value is reported as *not stated*, never as zero. Reconciliation results are included.
   - **Clause questions.** Retrieved chunks are split into sentences and scored by the cross-encoder.
4. **No-answer gate.** The answer is `Not found in the indexed documents.` when any of these holds:
   - best cross-encoder score < 0;
   - the question's content terms cover less than 34% of the workspace vocabulary;
   - a specific question term (for example "PAN", "cement") is absent from the workspace and from the best sentence, unless the score is very strong (≥ 3).
5. **Conflicts and precedence.**
   - If the evidence states different durations, amounts or dates, all of them are listed with citations (status `conflict`), never merged.
   - An "overrides / notwithstanding / prevails" sentence triggers resolution of the cross-reference ("Section 01"). The overridden clause is shown for comparison.
   - Statements from *other* documents (such as a service notice that "does not change the filing deadline") are surfaced, so amendments and contradictions are visible.
6. **Citations.** Each evidence sentence maps to its chunk, then to the page, the bbox (the union of its lines' bboxes) and the quote. `viewer_url=/documents/{doc}?page={p}&citation={id}` opens the page with the region highlighted. The original file can be opened at the same page.

## 7. Cache

- **Key:** `sha256(firm | client | normalized question | sorted document filter | index_version | model tag | ANSWER_VERSION)`.
- **TTL:** `CACHE_TTL_SECONDS`. **Bound:** `CACHE_MAX_ENTRIES_PER_CLIENT` per client; the oldest entries are evicted.
- **Invalidation:** on publish, delete or retry success, `index_version` changes and the client's rows are deleted. An answer computed while `index_version` changed is not stored.
- Cache hits are labelled in the response meta (`cache.status = hit`) and in the UI.

## 8. Citation and evidence mapping (provenance)

Every extracted value and every citation carries the same provenance tuple:

```
{document_id, filename, page (1-based), bbox [x0,y0,x1,y1] normalized 0..1, method native|ocr|derived, confidence}
```

The frontend draws the bbox over the authenticated page render (`PageView`). Because coordinates are normalized, the overlay is independent of render resolution and of the image format.

## 9. Frontend structure

The code is in `frontend/src` (React 19, Vite, TypeScript, Tailwind CSS v4, TanStack Query, React Router 7).

| Area | Files | Notes |
|---|---|---|
| Shell | `components/Layout.tsx` | Sidebar (firm switcher, role pill, firm-wide navigation, Processing Jobs badge), top bar (theme toggle, notifications, profile menu), mobile drawer. Admin-only items (Firm Settings) and staff-only items (Team & Access) are hidden in the UI, and the server enforces the same rules. |
| Notifications | `Layout.tsx`, `lib/activity.tsx` | Built from `/firms/activity`. The unread dot counts entries newer than the last-seen activity id stored in `localStorage` (`pd.seen.<user>.<firm>`), ignoring the user's own actions. |
| Dashboard | `pages/DashboardPage.tsx` | Stat cards with week-over-week change from `trend`, a status donut, recent uploads with a per-row menu (extraction, viewer, original, ask, retry for failed documents as staff, delete as admin with confirmation) and the activity timeline. |
| Firm-wide pages | `pages/HubPages.tsx`, `pages/AccountPages.tsx` | Documents, Processing Jobs (active / failed / done with retry), AI Assistant (pick a workspace, then open its chat with the question), Reports (14-day uploads, by type, by workspace; CSV export escapes cells that start with `= + - @` to prevent spreadsheet formula injection), Activity, Help, Appearance, Team & Access, Firm Settings. |
| Workspaces | `pages/WorkspacePages.tsx`, `components/ClientNav.tsx` | Card grid with live counts, overview with stat cards, and the workspace tab bar. |
| Theme | `lib/theme.tsx`, `index.css` | `ThemePrefs {appearance, automatic, accent, textSize}` stored under `pd.theme`. `applyPrefs` runs before the first render (no flash): it toggles `html.dark`, sets `--color-brand` / `--color-on-brand` for the accent, and sets the root font size (15 / 16 / 17.5 px). Colours come from CSS variables (`--color-surface`, `--color-brand-soft`, …), so every page follows the theme. |
| Shared UI | `components/ui.tsx` | Button, inputs, Card, StatusBadge (icon pills), PageHeader, Empty, segmented Tabs, Table. |
