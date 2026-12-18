# Practice Desk — Evaluation Report

_Run date: 2026-12-18 (test suites re-run the same day after the final changes). Environment: Windows 11, Python 3.12, CPU only, SQLite. Default pipeline: RapidOCR PP-OCRv5, bge-small embeddings, MiniLM cross-encoder, extractive answers (no LLM). Live deployment: AWS EC2 (eu-west-1) with Supabase Postgres and the Sarvam LLM wording step; see §4._

## How these results were produced

Every result below comes from an actual run. Nothing in this report was typed in by hand.

1. **Automated backend suite** (`backend/tests`, pytest). The tests drive the **real API** (FastAPI TestClient) and the **real worker pipeline** (`drain()`), using the supplied fixtures plus documents created inside the tests. The fixtures are uploaded through the normal upload endpoint. No extraction output or answer is pre-computed. Full transcript: [pytest_output.txt](pytest_output.txt). **Result: 43 passed, 0 failed (176.6 s).** The 14 tests added after the first evaluation cover:
   - the Sarvam LLM wording step: grounded rewrite, and fallback on ungrounded or failed output;
   - summary and single-field answers never being reworded;
   - the firm-wide dashboard lists staying inside each user's client scope (`test_10c`);
   - older PNG page renders being converted to WebP;
   - invoice summaries and "most recent / oldest invoice" questions (`test_14`).
2. **Frontend unit tests** (Vitest). They cover the answer renderer, including injection safety. Transcript: [vitest_output.txt](vitest_output.txt). **Result: 2 passed.**
3. **End-to-end smoke run.** All 15 fixtures were uploaded into four client workspaces through the API and processed by the worker. The production frontend build was then served by the API and checked over HTTP. The results are in §3.
4. **Live deployment checks** on https://63-32-255-114.sslip.io after the final changes: HTTP timings measured with curl and every page opened in a headless browser. The results are in §4.

Local paths in the transcripts are redacted to `<repo>` / `<venv>`.

## 1. Required tests

"Observed" restates what the passing assertions checked. The test name is given in Notes.

| # | Test | Input | Expected | Observed | Result | Notes |
|---|---|---|---|---|---|---|
| 1 | Selectable-text invoice | `04_OCR_And_Recovery/01_text_invoice.pdf` | Vendor, invoice number, date, line items, total, page references | Vendor **Northbay Supplies**, no. **JT-2026-014**, date **2026-12-02**, currency INR, total **11,890.00**. Line items match exactly (description, qty, unit price, amount), each with page and bbox. Reconciliation **match**. `ocr_pages = 0` | PASS | `test_01_selectable_text_invoice`. Also `test_01b`: the 2-page Juniper steel invoice gives **30 line items across p.1–2** and reconciles. Seller Northforge Steelworks / 05DEMOX0441J1ZX; bill-to Juniper Transit. |
| 2 | Scanned invoice | `03_scanned_invoice.png` | OCR runs; results inspectable; confidence and warnings | `ocr_pages = 1`, page method `ocr`, page confidence > 0.5, page text and render available. Invoice no. **QP-2026-031** with `method=ocr` and a confidence. Printed total **3,250.00**. Reconciliation **mismatch** (rows sum to 3,240.00). Warnings include `total_mismatch` and `handwritten_note` (the scribble) | PASS | `test_02_scanned_invoice`. The printed total is kept as printed and the discrepancy is reported, not corrected. |
| 3 | Juniper handwritten timber invoice | `01_Juniper_Transit/02_timber_handwritten_scan.pdf` | Legible handwriting read; ambiguous values stay warnings; discrepancy detected | Invoice **CT-205**, **24 line items**. Handwritten "**recheck freight**" note read and attached as a warning. Ambiguous marks kept as review warnings with page and bbox. Arithmetic check fails by **75.00**. Displayed total **273,877.48** kept as printed. `total_mismatch` warning | PASS | `test_03_handwritten_timber_invoice` |
| 4 | Long agreement (24 pages) | Cedar: "What is the claim deadline for delayed temperature-controlled shipments?" | Correct clause, page and surrounding context; not the generic deadline from the opening pages | Answer **14 calendar days**. Top citation `02_vendor_agreement_24_pages.pdf` **p.13**, section "13. Schedule C … > **13.2** Operative requirement", with surrounding context, bbox and a viewer URL to p.13. The answer also shows the override sentence ("overrides … Section 01") and resolves it to **§1.2 p.1 (30 calendar days)** for comparison. It also cites `01_cold_chain_service_notice.pdf`, which "does not change or state the filing deadline". The original file is downloadable | PASS | `test_04`, `test_04b` (the service notice does not amend the agreement), `test_04c` (raw search: top hit p.13 §13.2, clause-sized < 2000 chars) |
| 5 | No answer | "What is the CEO's favourite colour?" and "What interest rate applies to late payments?" (Cedar); "Who supplied the cement?" (Juniper); "What is the PAN of Arcbeam Rolling Works?" (Meridian) | "Not found in the indexed documents." and nothing invented | All four: status `not_found`, content starts with the exact phrase, and **no digits** after it (no invented values) | PASS | `test_05_no_answer`. The PAN case is a near miss: the entity exists, the identifier type does not. The absent-term rule catches it. |
| 6 | Duplicate upload | Same text invoice uploaded twice, then 2× in one batch, then once more after READY | No duplicate searchable record | 2nd and in-batch uploads return `duplicate: true` with the **same document_id**. The workspace still has **1 document**. Field, item and chunk counts are unchanged. Search returns hits from **1 document** | PASS | `test_06_duplicate_upload` |
| 7 | Corrupted PDF | `corrupted_invoice_expected_failure.pdf` + a valid file in the same batch | FAILED with a useful reason; other jobs continue | Corrupted file: **FAILED**, `failed_stage=extraction`, `error_code=unreadable_pdf`, readable message. **attempts = 1** (permanent errors are not retried). A `failed` job event is recorded. The valid file becomes **READY**. Chat never cites the failed document | PASS | `test_07_corrupted_pdf` |
| 8 | Retry after a transient failure | Upload with admin fault injection "transient indexing failure once" | Safe retry, no duplicate output | Automatic retry: READY after **2 attempts**, `retry_scheduled` event. Field, item and chunk counts are **identical** to a clean upload of the same content | PASS | `test_08`. Also: `08b` (failure until retries are exhausted gives FAILED/indexing/`retries_exhausted` and is not searchable; a **manual retry** gives READY with identical counts and unique chunk IDs; retrying a READY document gives 409), `08c` (permanent extraction failure is reported), `08d` (fault simulation is admin-only) |
| 9 | Cross-firm isolation | Two firms, the same file uploaded in each | No access across firms | Separate document IDs. For both directions, the other firm's client, document list, document, original, extraction, export, chat, search, upload and delete all return **404**. A chat filter that names another firm's document returns **404** | PASS | `test_09`. Also: `09b` (signup always creates a new, empty firm), `09c` (an invitation is bound to its email), `09d` (a forged JWT gives 401; switching to a firm you don't belong to is refused) |
| 10 | Client-level access | Firm with clients C1, C2; assigned accountant, unassigned accountant, client user of C1 | Assigned ok; unassigned denied; client user denied for another client | Assigned accountant: C1 **200**, list shows only C1. Unassigned: C1 **403**, empty list, chat **403**. Client user of C1: C1 200, C2 / C2's document / C2 chat **403**. An accountant cannot open another client's original (403), create clients or invite (403). After an admin assigns the accountant, access becomes 200 | PASS | `test_10`. Also `10b`: conversations are private to the user and scoped to the client. |
| 11 | Workspace-specific answers | "Who supplied the steel and what is their GSTIN?" in Juniper and in Meridian | Different answers grounded in each workspace | Juniper: **Northforge Steelworks, 05DEMOX0441J1ZX** (no mention of Rivetlane). Meridian: **Rivetlane Metals Distribution, 05DEMOX0071R1ZX** (no Northforge). The cited documents do not overlap. Meridian manufacturer question: **Arcbeam Rolling Works, 05DEMOX0105A1ZX**, citing the registration scan. The seller's GSTIN is **not** attributed to the manufacturer | PASS | `test_11`. Also `11b`: switching client starts a new conversation, and the timber answer does not leak into the other workspace. |
| 12 | Background processing | Workspace with a READY invoice; a new invoice uploaded and still QUEUED | Existing documents stay searchable; the new one is searchable after READY | While the new document was QUEUED, chat answered from the existing document (**Northbay Supplies**). The meta field reported `pending_documents = 1` with a "still processing" note, and neither chat nor search cited the queued document. After processing it became **READY** and the answer included **Northforge Steelworks**, with `pending_documents = 0` | PASS | `test_12_background_processing` (uses documents generated in the test, not only the fixtures) |
| 13 | Repeat-query reuse | Same question asked twice; then a new upload; then a delete | Second query uses the cache; index updates invalidate stale results | 1st: `miss` + stored. 2nd: **`hit`**, with identical content and citations. The same question in another client: `miss` (scoped). After uploading a new invoice: `miss` with a higher `index_version`, and the new document appears. After deleting it: `miss`, and it is gone from the answer | PASS | `test_13`. Also `13b`: the search cache is bounded per client (cap 3, 6 queries, 3 rows remain) and a repeated search is a hit. |

### Additional automated tests

| Test | Checks | Result |
|---|---|---|
| `test_status_transitions_and_fairness` | QUEUED → PROCESSING → READY. With a per-firm cap of 2, a busy firm cannot starve another (claim order A, B, A, then blocked) | PASS |
| `test_crashed_worker_lease_is_recovered` | A job whose worker "died" mid-run is re-queued when its lease expires (`lease_expired_requeued`) and finishes READY on attempt 2 | PASS |
| `test_upload_validation` | Empty file gives `empty_file`; wrong type or disguised content gives `unsupported_type`; workspace PDF cap gives `workspace_pdf_limit` | PASS |
| `test_citation_endpoint_rechecks_access` | The timber total answer reports 273,877.48 and the 75.00 mismatch. Its citation opens for the owner (200) and returns 404 to another firm | PASS |
| `test_10c_firm_wide_lists_stay_in_scope` | The dashboard's firm-wide endpoints (stats, documents across workspaces, activity) return everything to the owner but only assigned workspaces to an accountant. Filtering by a `client_id` the accountant is not assigned to, or (for the owner) another firm's client, returns an empty list. Stats and activity follow the same scope | PASS |
| `test_legacy_png_page_render_is_converted_to_webp` | A page rendered before the WebP change (stored as PNG) still loads, is served as `image/webp`, and is converted once on disk. New renders are WebP (`test_02` checks the content type) | PASS |
| `test_14_summary_and_most_recent_invoice` | "Summarise the most recent invoice" picks the invoice with the latest printed date (upload time breaks ties) and lists its extracted, cited facts. The expected document is computed from the extraction API, not hardcoded. "Total of the latest invoice" uses the same selector. In a workspace with no invoices, a summary request goes to clause search instead | PASS |
| `test_llm.py` (11 cases) | Sarvam wording step with mocked HTTP: a rewrite with valid citations is used; output citing evidence that was not supplied, uncited, rate-limited (429), truncated or empty falls back to the extractive answer (5 cases); `<think>` tags are stripped and "Not found" is respected; no call is made without a key or evidence; the cache key includes the writer; summary and single-field answers are never sent for rewording (2 cases) | PASS |
| Frontend `AnswerText` | Bold values and clickable `[n]` citation chips. HTML and `<script>` in answer text are rendered as text, never as markup | PASS (2) |

## 2. Long-agreement behaviour (§10 of the brief)

The brief asks the system to find the claim clause, look at the service notice, compare the two, decide whether one amends or contradicts the other, and cite pages. It must not simply return the generic deadline from the opening pages.

Observed answer for "What is the claim deadline for delayed temperature-controlled shipments?":

1. **Direct value:** **14 calendar days**, citing p.13, §13.2 (Schedule C, temperature-controlled shipments).
2. **Precedence:** the clause states that it "overrides the standard shipment deadline in Section 01". The engine resolves "Section 01" to **§1.2 on p.1 (30 calendar days)** and shows it *for comparison*, labelled as the provision that is overridden. It is never given as the answer.
3. **Other documents:** the cold-chain service notice is cited because it states that it *does not change or state the filing deadline*. So the notice neither amends nor contradicts the agreement, and the answer says so with a citation.
4. **Follow-up:** "Does the service notice change the claim deadline?" is answered from the notice's own sentence (`test_04b`).

None of this is specific to the fixtures. Override detection, cross-reference resolution and the "statements in other documents" step are generic rules over clause text.

## 3. End-to-end smoke run (all fixtures)

All 15 fixtures were uploaded through the API into four workspaces and processed by the worker in **239 s** (CPU).

- **14 READY.** The corrupted PDF is **FAILED** (`unreadable_pdf`).
- **Document types found:** invoice, register, gst_registration, credit_note, agreement, notice, other.

Answers observed:

Question wording below is paraphrased.

| Workspace | Question | Observed answer |
|---|---|---|
| Cedar | General claim deadline for standard shipments | 30 calendar days (§1.2) |
| Cedar | Deadline for invoice disputes | 20 business days (p.9) |
| Juniper | Who manufactured the safety footwear? | Lockstep Footwear Works, with a note that the seller (Dockstep) is a different entity |
| Juniper | Timber supplier / invoice date / total | Cedarline Timber Company / 2026-12-02 / 273,877.48 with the 75.00 mismatch reported |
| Juniper | Total of NST-441 | 112,406.80, reconciled |
| Meridian | Steel manufacturer | Arcbeam Rolling Works, GSTIN 05DEMOX0105A1ZX from the registration scan. Its handwritten note "Manufacturer copy - not the seller" is surfaced |
| Meridian | Which invoice does the credit note reference? / its total | RM-071 / −2,102.76 |
| Meridian | How many rows does the register state? | 173 stated, 173 extracted |
| Intake Lab | PO of the text invoice | JT-18 (the source reads "Purchase reference JT-18") |

**Live server check.** The API served the built SPA, with the worker running in the API process. Checks over HTTP:
- `/api/health` returned ok.
- `/` and the deep link `/documents/{id}?page=3&citation=…` returned the SPA.
- An unknown `/api/*` path returned a JSON 404.
- Login and the refresh cookie worked.
- Chat returned the cited 14-day answer.
- Page images were served with the Authorization header, and a token in the query string was **rejected (401)**.

## 4. Live deployment checks

Measured on the live site after the final deploy.

**Page images (WebP).** Page renders are stored as WebP at quality 85 instead of PNG.

| Page | PNG | WebP | PSNR |
|---|---|---|---|
| Live invoice page (served by the demo) | 331 KB | 95 KB | — |
| `03_scanned_invoice.png` | 139 KB | 37 KB | 46.0 dB |
| `01_text_invoice.pdf` | 139 KB | 32 KB | 46.4 dB |
| `01_steel_distributor_invoice.pdf` | 479 KB | 113 KB | 42.7 dB |

- A side-by-side crop of the busiest page at 2× zoom showed no visible difference.
- The live page image returned `200 image/webp` in about 1.1 s.
- The extraction page showed its image within the 8 s capture wait. Before the change it needed about 20 s on the same connection.

**API timings.**

| Endpoint | Time |
|---|---|
| Firm stats | 1.3 s |
| Firm-wide documents | 0.72 s |
| Document extraction | 0.84 s |

**UI.** Every page was opened in a headless browser, in light and dark mode, with no browser errors:
- dashboard, documents, processing jobs, AI assistant, reports, team, activity, help, settings and appearance;
- the notifications popover;
- workspace list, workspace overview, library, upload, processing and chat;
- extraction viewer, page viewer and sign-in.

**Demo seed.** After a redeploy and restart, no new duplicate-upload events were logged: files already present (same SHA-256) are skipped.

## 5. Calibration notes

The thresholds were chosen on the fixtures and then checked against questions written in the tests that are not in the fixtures.

- **Answer threshold.** The cross-encoder answer threshold is **0.0**. At −2.0, weakly related sentences were returned for unanswerable questions.
- **Absent-term rule.** A specific question term that does not occur anywhere in the workspace (e.g. "PAN", "cement") blocks an answer unless the evidence score is very strong (≥ 3.0). Generic question words ("happen", "many", "have") are excluded; before that exclusion they caused false "not found" answers.
- **Vocabulary coverage.** At least 34% of the question's content terms must occur in the workspace.
- **Supplier questions.** Documents are matched on how much of their line items and headings match the subject. This avoids answering "steel" from a footwear invoice that lists "steel-toe" boots.

## 6. Known limitations

- Handwriting in black ink that OCR cannot read is flagged as an *unread mark* with a bbox, but it is not labelled as handwriting (pen-ink labelling keys on colour).
- Question routing uses patterns over general accounting language. Unusual phrasings fall back to clause search, which still cites evidence or answers "not found".
- The optional LLM wording step (`LLM_PROVIDER=sarvam` or `anthropic`) was **not used** for the results above: they are from the extractive engine. The Sarvam path has offline tests (mocked HTTP) for valid citations, invalid or missing citations, rate limits, truncation and the not-found sentence. A live check against `sarvam-105b` (2026-12-18) returned reworded answers that kept every citation valid: the Schedule C 14-day answer with the §1.2 override, and the Meridian manufacturer with its own GSTIN. The no-answer question stayed "Not found", and a repeat question was a cache hit.
- The Docker image was **not built** on the development machine, because Docker is not installed there. It is built and run with Docker Compose on the AWS host that serves the live demo, from the same Dockerfile.
- Page images can still take a few seconds on slow connections to the Ireland host, even at WebP sizes; the server itself responds in about 1 s.
