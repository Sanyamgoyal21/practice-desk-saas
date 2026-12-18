# Practice Desk — High-Level Design

## 1. What the system does

Practice Desk is a multi-tenant document workspace for accounting firms.

- **Tenancy.** A *firm* is the tenant. Inside a firm, staff work in *client workspaces*.
- **Upload and processing.** Staff upload invoices, registrations and agreements (PDF, PNG or JPEG). A background worker turns each file into structured, page-referenced data:
  - fields;
  - line items;
  - parties (seller, bill-to, manufacturer, GST registrant);
  - warnings;
  - clause-level search chunks.
- **Chat.** Users can ask questions of one client workspace. Every answer cites the page and region it came from. When the evidence does not support an answer, the system says so instead of guessing.
- **Firm-wide overview.** A dashboard and firm-wide pages show documents, processing jobs, reports and activity across every workspace the signed-in user may open, and nothing beyond that.

## 2. Architecture

```mermaid
flowchart LR
  subgraph Browser
    SPA[React SPA<br/>access token in memory]
  end
  subgraph API["API service (FastAPI, stateless)"]
    AUTH[Auth + tenancy guard<br/>firm & client checked per request]
    DOCS[Upload / library / extraction / export]
    CHAT[Chat + search]
    CACHE[(Answer & search cache<br/>firm+client+index_version keyed)]
  end
  subgraph Worker["Worker service(s) (python -m app.worker)"]
    Q[DB job queue<br/>lease · backoff · per-firm fairness]
    EX[Extract stage<br/>native text · OCR · layout · fields · parties]
    IX[Index stage<br/>embeddings · atomic publish]
  end
  DB[(PostgreSQL<br/>tenancy, jobs, extraction,<br/>chunks+vectors, audit)]
  FS[(File storage<br/>originals: immutable<br/>page renders)]
  LLM[[Optional: Sarvam AI / Anthropic<br/>wording only, cited evidence in]]

  SPA -- "HTTPS /api (Bearer + httpOnly refresh cookie)" --> AUTH
  AUTH --> DOCS & CHAT
  DOCS -- "store original + SHA-256" --> FS
  DOCS -- "insert document + job (one txn)" --> DB
  Q -- "claim (UPDATE … WHERE status='queued')" --> DB
  Q --> EX --> IX
  EX -- "read original / write page renders" --> FS
  EX & IX -- "fields, chunks, vectors; index_version++" --> DB
  CHAT -- "READY chunks of this client only" --> DB
  CHAT <--> CACHE
  CHAT -. "optional" .-> LLM
```

### Components

**Web app (React SPA).**
- Public pages: a landing page (`/welcome`), sign-in, registration and firm onboarding.
- Firm-wide pages: dashboard (stat cards with week-over-week trends, status chart, recent uploads, activity timeline), Client Workspaces, Documents, AI Assistant, Processing Jobs, Team & Access, Reports, Activity, Help, Appearance, Firm Settings and Profile.
- Workspace pages: Overview, Documents, Upload, Processing, Ask (chat) and Members, plus the extraction, page and citation viewers.
- Appearance (light / dark / automatic, accent colour, text size) is a browser-only preference in `localStorage`. It holds no tenant data and is never sent to the server.
- The SPA never decides what a user may see. Every list it shows comes from an endpoint that applies the server-side scope.

**API (stateless FastAPI).**
- Authenticates every request.
- Resolves the active firm *from the token, not from the request body*.
- Checks client membership on every client-scoped route.
- Serves the built SPA in single-container deployments.

**Worker (same image, different command).**
- Polls the durable job queue that lives in the database.
- Runs `extract`, then `index`.
- Leases are extended with a heartbeat. A crashed worker's job is re-queued when its lease expires.

**PostgreSQL.**
- The single source of truth: tenancy, jobs, extraction output, chunks with their embedding vectors, conversations, citations, audit log and cache rows.
- The job row *is* the document status, so a broker and the DB can never disagree.

**File storage.**
- Originals are stored under a server-derived key (`firm/client/sha256`) and never modified. They are removed only when an admin deletes the document.
- Page renders for the extraction viewer and citation highlighting are stored as WebP (quality 85, longest side ≤ 1,500 px). WebP is about 75% smaller than PNG with no visible difference. Renders made before the switch were PNG; each is converted to WebP once, the first time it is requested. OCR works on its own in-memory render and does not read these files.

**Models (local, baked into the image).**
- RapidOCR (PP-OCRv5) for scans and handwriting.
- `BAAI/bge-small-en-v1.5` embeddings.
- `ms-marco-MiniLM-L-6-v2` cross-encoder reranker.

**Optional LLM.** With `LLM_PROVIDER=sarvam` (Sarvam AI, `sarvam-105b`) or `anthropic` (Claude), the model rewrites an already-grounded extractive answer from the cited evidence only. The rewrite is rejected (and the extractive answer kept) if it cites evidence that was not supplied.

## 3. Key flows

1. **Upload.** The API validates the file in this order:
   - size;
   - magic bytes (PDF/PNG/JPEG only);
   - page count;
   - image pixel limit;
   - the 50-PDF workspace cap.

   It then hashes the file. If the hash already exists in the same workspace, the upload returns the existing document marked `duplicate`. Otherwise it stores the original and inserts `documents` + `processing_jobs` in one transaction, and responds `202 QUEUED`.

2. **Processing.** The worker claims a job and runs:
   - **extract:** native text where it exists, OCR otherwise; layout; fields; line items; parties; reconciliation; warnings; chunks;
   - **index:** embeddings, then an atomic publish that sets `READY` and increments the client's `index_version`.

   Errors are classified:
   - transient errors retry with exponential backoff;
   - permanent errors (an unreadable PDF, for example) fail at once with a reason and the stage that failed;
   - extraction failures and indexing failures are reported separately.

3. **Chat.** The query runs only over `READY` chunks of the selected client, in four steps:
   1. hybrid search: BM25 + dense vectors, fused with RRF;
   2. cross-encoder rerank;
   3. sentence-level evidence selection;
   4. a no-answer gate.

   Each answer is stored with its citations: document, page, bbox and quote. Citations open the original file at that page.

4. **Cache.** The cache key covers firm, client, normalized question, document filter, `index_version`, model tag and pipeline version.
   - Publishing or deleting a document increments `index_version`, so stale entries can never be served.
   - Entries also expire by TTL and are capped per client.

## 4. Security model

**Tenant isolation.**
- Every tenant-owned row carries `firm_id`; client-owned rows also carry `client_id`.
- Every query filters on the firm from the JWT and on client membership.
- IDs from another firm return **404**, so the existence of foreign records is not revealed.
- Within the firm, a missing client assignment returns 403.

**Roles.**
- Owner and admin: manage the firm and see every client.
- Accountant and client user: see assigned clients only.
- Client users cannot upload, delete or manage.

**Sessions.**
- Short-lived access JWT, kept in memory only.
- Refresh token in an httpOnly, SameSite cookie scoped to `/api/auth`. It rotates on each refresh, is stored hashed, and is revocable.
- Tokens are never placed in URLs. Files are fetched with the Authorization header and opened as blob URLs.

**Firm-wide views.** The dashboard, firm-wide document list, reports, jobs and activity are computed from `accessible_client_ids(user)`: every client of the firm for owners and admins, only assigned clients for accountants and client users. A `client_id` filter outside that set matches nothing rather than widening the scope.

**Signup.** Registering always creates a *new* firm. The only way into an existing firm is an email-bound invitation.

**Uploaded content is data.**
- Answers are rendered without HTML.
- Originals are served with `X-Content-Type-Options: nosniff` and a sandbox CSP.
- LLM prompts wrap evidence as untrusted data.

**Secrets.**
- Secrets come only from the environment. `.env.example` has blank values.
- Production refuses to start with a default or short `JWT_SECRET`.
- Demo passwords are supplied at seed time and are never committed.

**Audit.** Uploads, duplicates, deletes, retries, membership changes, invitations and chats are written to `audit_logs`. Logs carry IDs, not document contents.

## 5. Scalability and capacity

| Concern | Approach |
|---|---|
| API throughput | Stateless; scale horizontally behind a load balancer. Sessions live in the DB and cookies. |
| Processing throughput | Run N worker replicas. Claims are atomic (`UPDATE … WHERE status='queued'`). `MAX_RUNNING_JOBS_PER_FIRM` stops one firm starving others. |
| Long documents | Work is per page. The 24-page agreement takes about 10 s natively. OCR pages take about 3–8 s each on CPU at 150 dpi. Configurable limits: 100 pages per PDF, 20 MB per file. |
| Search | Per-workspace in-memory index (BM25 + dense matrix), built lazily from DB vectors and keyed by `index_version`. At most 50 PDFs per workspace keeps it small (a few thousand chunks). For bigger workspaces, move vectors to pgvector/HNSW; the `search()` interface stays the same. |
| Repeat questions | The cache answers in milliseconds instead of about 1–2 s for rerank. |
| Dashboard and firm-wide lists | Week-over-week counts come from 2 aggregate queries using conditional counts. The firm-wide document list loads all jobs in one batch query, avoiding a query per row. Lists are capped (documents ≤ 500, activity ≤ 100). |
| Page images | WebP renders (~95 KB for a dense invoice page, versus ~330 KB as PNG) with a one-hour private browser cache. |
| Storage | Originals are content-addressed. Page renders can be regenerated. Deploy on an object store (S3/GCS) behind the same `storage` service interface. |

**Rough capacity for one 2-vCPU worker** (measured on the fixtures):
- about 15 mixed documents in 4 minutes, so roughly 200 documents an hour;
- OCR-heavy scans are the main cost.

## 6. Failure handling

| Failure | Behaviour |
|---|---|
| Corrupted or encrypted PDF | Permanent: `FAILED`, stage `extraction`, code `unreadable_pdf`, readable message. Other jobs are unaffected. |
| OCR or embedding provider error | Transient: retried with backoff up to `JOB_MAX_ATTEMPTS`, then `FAILED` (`retries_exhausted`) with the stage recorded. |
| Worker crash mid-job | The lease expires, the job is re-queued (`lease_expired_requeued` event) and re-runs idempotently. Derived rows are cleared or overwritten, never duplicated. |
| Manual retry | Allowed only for `FAILED` documents. It re-runs from the failed stage and produces no duplicate chunks or fields. |
| Duplicate upload | The same SHA-256 in the same workspace returns the existing document. The same bytes in another firm become an independent record. |
| Index changes during answering | The answer is returned but not cached when `index_version` moved while it was being computed. |
| Optional LLM unavailable or refusing | Falls back to the extractive answer. The meta field records `writer`. |

## 7. Deployment (live demo)

```mermaid
flowchart LR
  U[Browser] -- HTTPS --> C[Caddy<br/>Let's Encrypt TLS, reverse proxy]
  subgraph EC2["AWS EC2 c7i-flex.large · eu-west-1 · Docker Compose"]
    C --> A[api<br/>FastAPI + built SPA]
    W[worker<br/>same image]
    V[(EBS data volume<br/>originals + page renders)]
    A --- V
    W --- V
  end
  A & W -- "pooler URLs" --> S[(Supabase Postgres)]
  A -. "optional wording" .-> L[[Sarvam AI]]
```

- One image is built on the host and used by both `api` and `worker`. Caddy provides HTTPS on an `sslip.io` hostname tied to an Elastic IP.
- Secrets (database URLs, `JWT_SECRET`, `DEMO_PASSWORD`, the Sarvam key) live in an `.env` file on the host only.
- The demo seed runs at start-up and is idempotent: files already present in a workspace (same SHA-256) are skipped, so restarts do not create duplicate documents or audit events.
- Redeploy: `git pull`, `docker compose build api`, `docker compose up -d`. See [deploy/aws/](../deploy/aws/).

## 8. Cost

- **Default:** no paid APIs. OCR, embeddings and reranking all run locally on CPU.
- **Hosting:** one small VM or PaaS container (2 vCPU / 4 GB) plus managed Postgres is enough for a demo and small firms.
- **Optional LLM wording:** one Sarvam (or Claude) call per *uncached* answer, with reasoning off and at most 1,024 output tokens. Cached repeats cost nothing.
