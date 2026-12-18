import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ChevronLeft, ChevronRight, Download, ExternalLink, FileUp, RefreshCw, Trash2, UploadCloud } from "lucide-react";
import { Fragment, useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { api, downloadFile, openOriginal } from "../api/client";
import type { Citation, Doc, DocStatusOut, Extraction, UploadResult, Warning } from "../api/types";
import { PageView, type Highlight } from "../components/PageView";
import { Badge, Button, Card, CardHeader, Empty, ErrorNote, fmtBytes, fmtDate, fmtNum, Input, PageHeader, Select, Spinner, StatusBadge, Table, Tabs } from "../components/ui";
import { isAdmin, isStaff, useAuth } from "../lib/auth";
import { ClientHeader } from "./WorkspacePages";

const ACCEPT = ".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg";
const FAULTS = [
  ["", "No simulation"], ["extract_transient_once", "Transient extraction failure (recovers automatically)"],
  ["index_transient_once", "Transient indexing failure (recovers automatically)"], ["index_transient_always", "Indexing keeps failing (needs manual retry)"],
  ["extract_permanent", "Permanent extraction failure"],
];

export function useDocuments(clientId: string, poll = false) {
  return useQuery({
    queryKey: ["documents", clientId],
    queryFn: () => api<Doc[]>(`/clients/${clientId}/documents`),
    refetchInterval: (q) => (poll || (q.state.data ?? []).some((d) => d.status === "QUEUED" || d.status === "PROCESSING") ? 2000 : false),
  });
}

export function UploadPage() {
  const { id = "" } = useParams();
  const { firm } = useAuth();
  const qc = useQueryClient();
  const nav = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [drag, setDrag] = useState(false);
  const [simulate, setSimulate] = useState("");
  const [results, setResults] = useState<UploadResult[] | null>(null);
  const upload = useMutation({
    mutationFn: async () => {
      const form = new FormData();
      files.forEach((f) => form.append("files", f));
      if (simulate) form.append("simulate", simulate);
      return api<{ results: UploadResult[] }>(`/clients/${id}/documents`, { form });
    },
    onSuccess: (r) => { setResults(r.results); setFiles([]); qc.invalidateQueries({ queryKey: ["documents", id] }); qc.invalidateQueries({ queryKey: ["client", id] }); },
  });
  const add = (list: FileList | null) => list && setFiles((prev) => [...prev, ...Array.from(list)].slice(0, 20));
  if (!isStaff(firm?.role)) return <><ClientHeader id={id} title="Upload" /><Empty title="Client users cannot upload documents" /></>;
  return (
    <>
      <ClientHeader id={id} title="Upload documents" />
      <Card className="p-5">
        <div
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); add(e.dataTransfer.files); }}
          onClick={() => input.current?.click()}
          className={"flex cursor-pointer flex-col items-center rounded-lg border-2 border-dashed px-6 py-10 text-center " + (drag ? "border-brand bg-brand-soft" : "border-line hover:bg-stone-50")}
        >
          <UploadCloud className="h-8 w-8 text-brand" />
          <p className="mt-2 text-sm font-medium">Drop PDF, PNG or JPEG files here, or click to choose</p>
          <p className="mt-1 text-xs text-muted">Up to 20 files per upload · type is checked from file content · identical files are de-duplicated · max 50 PDFs per workspace</p>
          <input ref={input} type="file" multiple accept={ACCEPT} className="hidden" onChange={(e) => { add(e.target.files); e.target.value = ""; }} />
        </div>
        {files.length > 0 && (
          <ul className="mt-4 divide-y divide-line rounded-md border border-line">
            {files.map((f, i) => (
              <li key={i} className="flex items-center justify-between px-3 py-2 text-sm"><span className="flex items-center gap-2"><FileUp className="h-4 w-4 text-muted" />{f.name}</span><span className="flex items-center gap-3 text-muted">{fmtBytes(f.size)}<button aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((_, j) => j !== i))}><Trash2 className="h-4 w-4" /></button></span></li>
            ))}
          </ul>
        )}
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <Button disabled={!files.length} loading={upload.isPending} onClick={() => upload.mutate()}>Upload {files.length || ""} file{files.length === 1 ? "" : "s"}</Button>
          {isAdmin(firm?.role) && (
            <label className="flex items-center gap-2 text-sm text-muted">Failure simulation (demo):
              <Select value={simulate} onChange={(e) => setSimulate(e.target.value)}>{FAULTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
            </label>
          )}
        </div>
        <div className="mt-3"><ErrorNote error={upload.error} /></div>
      </Card>
      {results && (
        <Card className="mt-4">
          <CardHeader title="Upload result" sub="Accepted files are queued and processed in the background." action={<Button size="sm" variant="secondary" onClick={() => nav(`/clients/${id}/processing`)}>Watch processing</Button>} />
          <Table head={["File", "Result", "Status"]}>
            {results.map((r, i) => (
              <tr key={i}>
                <td className="px-3 py-2">{r.filename}</td>
                <td className="px-3 py-2">{r.accepted ? (r.duplicate ? <Badge tone="info">Duplicate of an existing document — not added again</Badge> : <Badge tone="good">Accepted</Badge>) : <Badge tone="bad">{r.error}</Badge>}</td>
                <td className="px-3 py-2">{r.status && <StatusBadge status={r.status} />}</td>
              </tr>
            ))}
          </Table>
        </Card>
      )}
    </>
  );
}

function JobDetail({ doc }: { doc: Doc }) {
  const qc = useQueryClient();
  const { firm } = useAuth();
  const st = useQuery({ queryKey: ["status", doc.id, doc.status], queryFn: () => api<DocStatusOut>(`/documents/${doc.id}/status`) });
  const retry = useMutation({
    mutationFn: () => api(`/documents/${doc.id}/retry`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["documents", doc.client_id] }),
  });
  return (
    <div className="bg-stone-50 px-4 py-3 text-sm">
      {doc.status === "FAILED" && (
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-md border border-bad/30 bg-bad-soft px-3 py-2 text-bad">
          <span><strong>{doc.failed_stage === "indexing" ? "Indexing failed" : "Extraction failed"}</strong> ({doc.error_code}): {doc.error_message}</span>
          {isStaff(firm?.role) && <Button size="sm" variant="secondary" loading={retry.isPending} onClick={() => retry.mutate()}><RefreshCw className="h-3.5 w-3.5" />Retry {doc.failed_stage}</Button>}
        </div>
      )}
      {st.data?.job && <p className="mb-2 text-xs text-muted">Job stage <strong>{st.data.job.stage}</strong> · status {st.data.job.status} · attempt {st.data.job.attempts}/{st.data.job.max_attempts}{st.data.job.fault_injection && ` · simulation: ${st.data.job.fault_injection}`}</p>}
      <ol className="space-y-1">
        {(st.data?.events ?? []).map((e, i) => (
          <li key={i} className="flex gap-3 text-xs"><span className="w-36 shrink-0 text-muted">{fmtDate(e.created_at)}</span><span className="w-28 shrink-0 font-medium">{e.event.replace(/_/g, " ")}</span><span className="text-muted">{e.stage}{e.attempt ? ` · attempt ${e.attempt}` : ""}{e.message ? ` · ${e.message}` : ""}</span></li>
        ))}
      </ol>
      <ErrorNote error={retry.error} />
    </div>
  );
}

export function ProcessingPage() {
  const { id = "" } = useParams();
  const docs = useDocuments(id, true);
  const [open, setOpen] = useState<string | null>(null);
  const list = [...(docs.data ?? [])].sort((a, b) => (a.status === "READY" ? 1 : 0) - (b.status === "READY" ? 1 : 0));
  return (
    <>
      <ClientHeader id={id} title="Processing status" />
      <p className="mb-3 text-sm text-muted">Documents move QUEUED → PROCESSING → READY. Only READY documents are searchable. Failures show whether extraction or indexing failed, and can be retried safely. This page refreshes automatically.</p>
      <Card>
        {docs.isLoading ? <Spinner /> : list.length === 0 ? <Empty title="Nothing uploaded yet" /> : (
          <Table head={["Document", "Status", "Pages", "OCR", "Updated", ""]}>
            {list.map((d) => (
              <Fragment key={d.id}>
                <tr className="hover:bg-stone-50">
                  <td className="px-3 py-2">{d.filename}</td>
                  <td className="px-3 py-2"><StatusBadge status={d.status} />{d.failed_stage && <span className="ml-1 text-xs text-bad">{d.failed_stage}</span>}</td>
                  <td className="px-3 py-2 tabular-nums">{d.page_count ?? "—"}</td>
                  <td className="px-3 py-2 tabular-nums">{d.ocr_pages ? `${d.ocr_pages} pg · ${Math.round((d.mean_ocr_confidence ?? 0) * 100)}%` : "—"}</td>
                  <td className="px-3 py-2 text-muted">{fmtDate(d.updated_at)}</td>
                  <td className="px-3 py-2 text-right"><Button size="sm" variant="ghost" onClick={() => setOpen(open === d.id ? null : d.id)}>{open === d.id ? "Hide" : "Details"}</Button></td>
                </tr>
                {open === d.id && <tr><td colSpan={6} className="p-0"><JobDetail doc={d} /></td></tr>}
              </Fragment>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}

export function LibraryPage() {
  const { id = "" } = useParams();
  const { firm } = useAuth();
  const qc = useQueryClient();
  const docs = useDocuments(id);
  const [q, setQ] = useState("");
  const [status, setStatus] = useState("");
  const del = useMutation({ mutationFn: (docId: string) => api(`/documents/${docId}`, { method: "DELETE" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["documents", id] }) });
  const list = (docs.data ?? []).filter((d) => d.filename.toLowerCase().includes(q.toLowerCase()) && (!status || d.status === status));
  return (
    <>
      <ClientHeader id={id} title="Document library" />
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <Input className="max-w-xs" placeholder="Search by filename" value={q} onChange={(e) => setQ(e.target.value)} />
        <Select value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option>{["READY", "QUEUED", "PROCESSING", "FAILED"].map((s) => <option key={s}>{s}</option>)}</Select>
        <div className="ml-auto flex gap-2">
          <Button variant="secondary" size="sm" onClick={() => downloadFile(`/clients/${id}/export?format=json`, "client-extractions.json")}><Download className="h-3.5 w-3.5" />Export JSON</Button>
          <Button variant="secondary" size="sm" onClick={() => downloadFile(`/clients/${id}/export?format=csv`, "client-line-items.csv")}><Download className="h-3.5 w-3.5" />Line items CSV</Button>
        </div>
      </div>
      <Card>
        {docs.isLoading ? <Spinner /> : list.length === 0 ? <Empty title="No documents match" /> : (
          <Table head={["Document", "Type", "Status", "Pages", "Review", "Uploaded", ""]}>
            {list.map((d) => (
              <tr key={d.id} className="hover:bg-stone-50">
                <td className="px-3 py-2">{d.status === "READY" ? <Link className="font-medium hover:underline" to={`/documents/${d.id}/extraction`}>{d.filename}</Link> : d.filename}<div className="text-xs text-muted">{fmtBytes(d.size_bytes)} · sha256 {d.sha256.slice(0, 10)}…</div></td>
                <td className="px-3 py-2">{d.doc_type ? <Badge>{d.doc_type.replace("_", " ")}</Badge> : "—"}</td>
                <td className="px-3 py-2"><StatusBadge status={d.status} /></td>
                <td className="px-3 py-2 tabular-nums">{d.page_count ?? "—"}</td>
                <td className="px-3 py-2">{d.warning_count ? <Badge tone="warn"><AlertTriangle className="h-3 w-3" />{d.warning_count}</Badge> : d.status === "READY" ? <Badge tone="good">clean</Badge> : "—"}</td>
                <td className="px-3 py-2 text-muted">{fmtDate(d.created_at)}</td>
                <td className="px-3 py-2 text-right whitespace-nowrap">
                  {d.status === "READY" && <Link to={`/documents/${d.id}`}><Button size="sm" variant="ghost">View</Button></Link>}
                  {isAdmin(firm?.role) && <Button size="sm" variant="ghost" aria-label="Delete" onClick={() => confirm(`Delete ${d.filename}? It will no longer be searchable.`) && del.mutate(d.id)}><Trash2 className="h-3.5 w-3.5" /></Button>}
                </td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
    </>
  );
}

// ------------------------------------------------------------------ extraction viewer
function useExtraction(docId: string) {
  return useQuery({ queryKey: ["extraction", docId], queryFn: () => api<Extraction>(`/documents/${docId}/extraction`) });
}

const sevTone = (s: Warning["severity"]) => (s === "error" ? "bad" : s === "review" ? "warn" : "info");

export function ExtractionPage() {
  const { docId = "" } = useParams();
  const ex = useExtraction(docId);
  const [tab, setTab] = useState<"fields" | "items" | "parties" | "warnings" | "text">("fields");
  const [page, setPage] = useState(1);
  const [focus, setFocus] = useState<Highlight | null>(null);
  const go = (p: number | null, bbox: any, label?: string) => { if (p) setPage(p); if (bbox) setFocus({ bbox, tone: "focus", label }); };
  if (ex.isLoading) return <Spinner />;
  if (ex.error) return <ErrorNote error={ex.error} />;
  const d = ex.data!;
  const pg = d.pages.find((p) => p.page === page);
  const warnHl: Highlight[] = d.warnings.filter((w) => w.page === page && w.bbox && w.severity !== "info").map((w) => ({ bbox: w.bbox!, tone: "warn", label: w.message }));
  const recon = d.reconciliation;
  return (
    <>
      <PageHeader crumbs={<><Link className="hover:underline" to={`/clients/${d.document.client_id}/documents`}>Document library</Link> / extraction</>}
        title={d.document.filename}
        sub={<>{d.document.doc_type?.replace("_", " ")} · {d.document.page_count} page(s) · {d.document.ocr_pages ? `${d.document.ocr_pages} OCR page(s), mean confidence ${Math.round((d.document.mean_ocr_confidence ?? 0) * 100)}%` : "selectable text"}</>}
        actions={<>
          <Link to={`/documents/${docId}?page=${page}`}><Button variant="secondary" size="sm">Page viewer</Button></Link>
          <Button variant="secondary" size="sm" onClick={() => openOriginal(docId, page)}><ExternalLink className="h-3.5 w-3.5" />Original</Button>
          <Button size="sm" onClick={() => downloadFile(`/documents/${docId}/export`, d.document.filename.replace(/\.\w+$/, "") + ".extraction.json")}><Download className="h-3.5 w-3.5" />JSON</Button>
        </>} />
      {recon?.status && recon.status !== "match" && recon.checks?.some((c: any) => !c.ok) && (
        <div className="mb-4 rounded-md border border-warn/30 bg-warn-soft px-3 py-2 text-sm text-warn">
          <strong>Totals do not reconcile — reported, not corrected.</strong>{" "}
          {recon.checks.filter((c: any) => !c.ok).map((c: any) => `${c.check.replace(/_/g, " ")}: computed ${fmtNum(c.computed)} vs displayed ${fmtNum(c.displayed)} (difference ${fmtNum(c.difference)})`).join("; ")}
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-2">
        <div>
          <div className="mb-2 flex items-center justify-between text-sm">
            <Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => { setPage(page - 1); setFocus(null); }}><ChevronLeft className="h-4 w-4" /></Button>
            <span>Page {page} of {d.pages.length} {pg && <span className="text-muted">· {pg.method}{pg.rotation_applied ? ` · rotated ${pg.rotation_applied}°` : ""}</span>}</span>
            <Button size="sm" variant="ghost" disabled={page >= d.pages.length} onClick={() => { setPage(page + 1); setFocus(null); }}><ChevronRight className="h-4 w-4" /></Button>
          </div>
          <PageView imagePath={pg?.image_url ?? null} alt={`Page ${page}`} highlights={[...warnHl, ...(focus ? [focus] : [])]} />
          <p className="mt-1 text-xs text-muted">Red boxes: items needing review. Click a value on the right to locate it.</p>
        </div>
        <Card className="min-w-0 self-start">
          <div className="px-3 pt-2">
            <Tabs value={tab} onChange={setTab} items={[
              { value: "fields", label: "Fields" }, { value: "items", label: `Line items (${d.line_items.length})` }, { value: "parties", label: "Parties" },
              { value: "warnings", label: `Review (${d.warnings.filter((w) => w.severity !== "info").length})` }, { value: "text", label: "Transcription" },
            ]} />
          </div>
          <div className="max-h-[75vh] overflow-auto">
            {tab === "fields" && (
              <Table head={["Field", "Value", "Source"]}>
                {d.fields.filter((f) => f.group !== "party").map((f) => (
                  <tr key={f.group + f.name} className="cursor-pointer hover:bg-stone-50" onClick={() => go(f.source.page, f.source.bbox, f.name)}>
                    <td className="px-3 py-1.5 text-muted">{f.name.replace(/_/g, " ")}</td>
                    <td className="px-3 py-1.5 font-medium">{f.value ?? <span className="text-warn">missing</span>}</td>
                    <td className="px-3 py-1.5 text-xs text-muted">p.{f.source.page ?? "—"} · {f.source.method}{f.source.confidence != null && f.source.method === "ocr" ? ` ${Math.round(f.source.confidence * 100)}%` : ""}</td>
                  </tr>
                ))}
              </Table>
            )}
            {tab === "items" && (d.line_items.length ? (
              <Table head={["#", "Description", "Qty", "Unit price", "Amount", "p."]}>
                {d.line_items.map((it) => (
                  <tr key={it.row_index} className={"cursor-pointer hover:bg-stone-50 " + ((it.source.confidence ?? 1) < 0.8 ? "bg-warn-soft/50" : "")} onClick={() => go(it.source.page, it.source.bbox)}>
                    <td className="px-3 py-1.5 text-muted">{it.row_index + 1}</td>
                    <td className="px-3 py-1.5">{it.description ?? <span className="text-warn">missing</span>}{it.sku && <div className="text-xs text-muted">{it.sku}</div>}</td>
                    <td className="px-3 py-1.5 tabular-nums">{it.quantity ?? <span className="text-warn">—</span>}</td>
                    <td className="px-3 py-1.5 tabular-nums">{fmtNum(it.unit_price)}</td>
                    <td className="px-3 py-1.5 tabular-nums">{it.amount === null ? <span className="text-warn">missing</span> : fmtNum(it.amount)}</td>
                    <td className="px-3 py-1.5 text-xs text-muted">{it.source.page}</td>
                  </tr>
                ))}
              </Table>
            ) : <Empty title="No line items in this document" />)}
            {tab === "parties" && (d.parties.length ? (
              <Table head={["Role", "Name", "GSTIN", "p."]}>
                {d.parties.map((p, i) => (
                  <tr key={i} className="cursor-pointer hover:bg-stone-50" onClick={() => go(p.source.page, p.source.bbox, p.role)}>
                    <td className="px-3 py-1.5"><Badge>{p.role.replace("_", " ")}</Badge></td>
                    <td className="px-3 py-1.5">{p.name ?? "—"}</td>
                    <td className="px-3 py-1.5 font-mono text-xs">{p.gstin ?? <span className="text-muted">not printed</span>}</td>
                    <td className="px-3 py-1.5 text-xs text-muted">{p.source.page}</td>
                  </tr>
                ))}
              </Table>
            ) : <Empty title="No party blocks detected" />)}
            {tab === "warnings" && (d.warnings.length ? (
              <ul className="divide-y divide-line">
                {d.warnings.map((w, i) => (
                  <li key={i} className="cursor-pointer px-3 py-2 text-sm hover:bg-stone-50" onClick={() => go(w.page, w.bbox, w.message)}>
                    <div className="flex items-center gap-2"><Badge tone={sevTone(w.severity)}>{w.severity}</Badge><span className="font-medium">{w.code.replace(/_/g, " ")}</span><span className="ml-auto text-xs text-muted">p.{w.page ?? "—"}{w.confidence != null ? ` · ${Math.round(w.confidence * 100)}%` : ""}</span></div>
                    <p className="mt-1 text-muted">{w.message}</p>
                    {w.anchor_text && <p className="mt-0.5 font-mono text-xs">“{w.anchor_text}”</p>}
                  </li>
                ))}
              </ul>
            ) : <Empty title="No warnings" />)}
            {tab === "text" && <pre className="whitespace-pre-wrap p-3 font-mono text-xs leading-relaxed">{pg?.text}</pre>}
          </div>
        </Card>
      </div>
    </>
  );
}

// ------------------------------------------------------------------ page viewer (with citation highlight)
export function ViewerPage() {
  const { docId = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const ex = useExtraction(docId);
  const citationId = params.get("citation");
  const cit = useQuery({ queryKey: ["citation", citationId], enabled: !!citationId, queryFn: () => api<Citation>(`/citations/${citationId}`) });
  const page = Number(params.get("page") ?? cit.data?.page ?? 1);
  const highlights = useMemo<Highlight[]>(() => (cit.data && cit.data.page === page && cit.data.bbox ? [{ bbox: cit.data.bbox, tone: "focus", label: cit.data.quote }] : []), [cit.data, page]);
  if (ex.isLoading) return <Spinner />;
  if (ex.error) return <ErrorNote error={ex.error} />;
  const d = ex.data!;
  const pg = d.pages.find((p) => p.page === page);
  const setPage = (p: number) => { const n = new URLSearchParams(params); n.set("page", String(p)); setParams(n); };
  return (
    <>
      <PageHeader crumbs={<><Link className="hover:underline" to={`/clients/${d.document.client_id}/documents`}>Document library</Link> / viewer</>} title={d.document.filename}
        actions={<><Link to={`/documents/${docId}/extraction`}><Button variant="secondary" size="sm">Extraction</Button></Link><Button size="sm" onClick={() => openOriginal(docId, page)}><ExternalLink className="h-3.5 w-3.5" />Open original at p.{page}</Button></>} />
      {cit.data && (
        <Card className="mb-4 border-amber-300 bg-amber-50/60 p-3 text-sm">
          <div className="text-xs text-muted">Cited passage · p.{cit.data.page}{cit.data.section_path && ` · ${cit.data.section_path}`}</div>
          <p className="mt-1">“{cit.data.quote}”</p>
        </Card>
      )}
      <div className="grid gap-4 lg:grid-cols-[1fr_220px]">
        <div>
          <div className="mb-2 flex items-center justify-between text-sm">
            <Button size="sm" variant="ghost" disabled={page <= 1} onClick={() => setPage(page - 1)}><ChevronLeft className="h-4 w-4" />Previous</Button>
            <span>Page {page} / {d.pages.length}</span>
            <Button size="sm" variant="ghost" disabled={page >= d.pages.length} onClick={() => setPage(page + 1)}>Next<ChevronRight className="h-4 w-4" /></Button>
          </div>
          <PageView imagePath={pg?.image_url ?? null} alt={`Page ${page}`} highlights={highlights} />
        </div>
        <Card className="self-start p-2">
          <div className="px-2 py-1 text-xs font-medium text-muted">Pages</div>
          <div className="grid max-h-[70vh] grid-cols-4 gap-1 overflow-auto lg:grid-cols-3">
            {d.pages.map((p) => (
              <button key={p.page} onClick={() => setPage(p.page)} className={"rounded border px-1 py-1.5 text-xs " + (p.page === page ? "border-brand bg-brand-soft font-medium" : "border-line hover:bg-stone-50")}>
                {p.page}{cit.data?.page === p.page && " •"}
              </button>
            ))}
          </div>
        </Card>
      </div>
    </>
  );
}
