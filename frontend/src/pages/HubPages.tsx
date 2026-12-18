import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ArrowRight, BookOpen, Check, Download, FileSearch, FileText, HelpCircle, Layers, LifeBuoy, MessageSquare,
  RefreshCw, Search, Send, ShieldCheck, Sparkles, Upload, Users,
} from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api/client";
import type { Activity, Client, FirmDoc, FirmStats } from "../api/types";
import { Button, cn, Empty, ErrorNote, PageHeader, Spinner, Textarea } from "../components/ui";
import { ACTION_LABEL, activityIcon, activitySubject, actorLabel, TONE_CLS, usePopover } from "../lib/activity";
import { isStaff, useAuth } from "../lib/auth";
import { ACCENTS, useTheme, type TextSize } from "../lib/theme";
import { DocRowMenu, FileIcon, fmtWhen, StatusPill } from "./DashboardPage";

// ------------------------------------------------------------------ shared bits
export function Segmented<T extends string>({ value, onChange, items, label }: { value: T; onChange: (v: T) => void; items: { value: T; label: ReactNode }[]; label: string }) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex rounded-[10px] bg-stone-100 p-[3px]">
      {items.map((i) => (
        <button key={i.value} role="radio" aria-checked={value === i.value} onClick={() => onChange(i.value)}
          className={cn("rounded-[8px] px-3.5 py-1.5 text-[13px] font-medium transition-all",
            value === i.value ? "bg-surface text-ink shadow-[0_1px_3px_rgba(0,0,0,.15)]" : "text-muted hover:text-ink")}>{i.label}</button>
      ))}
    </div>
  );
}
const Box = ({ className, children }: { className?: string; children: ReactNode }) =>
  <section className={cn("rounded-2xl border border-line bg-surface shadow-[0_1px_2px_rgba(0,0,0,.04)]", className)}>{children}</section>;

function useFirmDocs(params: Record<string, string | undefined>, poll?: number) {
  const qs = new URLSearchParams(Object.entries(params).filter(([, v]) => v) as [string, string][]).toString();
  return useQuery({ queryKey: ["firm-docs", qs], queryFn: () => api<FirmDoc[]>(`/firms/documents${qs ? `?${qs}` : ""}`), refetchInterval: poll });
}
const useClients = () => useQuery({ queryKey: ["clients"], queryFn: () => api<Client[]>("/clients") });

function UploadPicker() {
  const clients = useClients();
  const nav = useNavigate();
  const [open, setOpen, ref] = usePopover<HTMLDivElement>();
  const list = clients.data ?? [];
  return (
    <div className="relative" ref={ref}>
      <Button onClick={() => (list.length === 1 ? nav(`/clients/${list[0].id}/upload`) : setOpen(!open))} disabled={!list.length}><Upload className="h-4 w-4" />Upload</Button>
      {open && (
        <div className="menu-pop right-0 top-11 w-64" role="menu">
          <div className="px-2.5 py-1.5 text-xs text-muted">Upload into which workspace?</div>
          {list.map((c) => <button key={c.id} role="menuitem" className="menu-item" onClick={() => nav(`/clients/${c.id}/upload`)}><Layers className="h-4 w-4" /><span className="truncate">{c.name}</span></button>)}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ Documents
type StatusFilter = "ALL" | "READY" | "ACTIVE" | "FAILED";
const STATUS_PARAM: Record<StatusFilter, string | undefined> = { ALL: undefined, READY: "READY", ACTIVE: "QUEUED,PROCESSING", FAILED: "FAILED" };

export function DocumentsPage() {
  const { firm } = useAuth();
  const [sp, setSp] = useSearchParams();
  const status = (({ READY: "READY", FAILED: "FAILED", ACTIVE: "ACTIVE" } as Record<string, StatusFilter>)[sp.get("status") ?? ""] ?? "ALL");
  const client = sp.get("client") ?? "";
  const [q, setQ] = useState(sp.get("q") ?? "");
  const clients = useClients();
  const docs = useFirmDocs({ status: STATUS_PARAM[status], client_id: client || undefined, q: sp.get("q") || undefined }, 5000);
  const set = (k: string, v: string) => { const n = new URLSearchParams(sp); v ? n.set(k, v) : n.delete(k); setSp(n, { replace: true }); };
  return (
    <>
      <PageHeader title="Documents" sub="Every document across the client workspaces you can open." actions={isStaff(firm?.role) && <UploadPicker />} />
      <div className="mb-4 flex flex-wrap items-center gap-3">
        <form className="relative" onSubmit={(e) => { e.preventDefault(); set("q", q.trim()); }}>
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
          <input value={q} onChange={(e) => setQ(e.target.value)} onBlur={() => set("q", q.trim())} placeholder="Search file names" aria-label="Search documents"
            className="h-9 w-64 rounded-[10px] border border-line bg-surface pl-9 pr-3 text-sm focus:border-brand focus:outline-none" />
        </form>
        <Segmented label="Status" value={status} onChange={(v) => set("status", v === "ALL" ? "" : v)}
          items={[{ value: "ALL", label: "All" }, { value: "READY", label: "Ready" }, { value: "ACTIVE", label: "In progress" }, { value: "FAILED", label: "Failed" }]} />
        <select aria-label="Workspace" value={client} onChange={(e) => set("client", e.target.value)} className="h-9 rounded-[10px] border border-line bg-surface px-2 text-sm">
          <option value="">All workspaces</option>
          {(clients.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
        {docs.data && <span className="ml-auto text-sm text-muted">{docs.data.length} document{docs.data.length === 1 ? "" : "s"}</span>}
      </div>
      <Box>
        <ErrorNote error={docs.error} />
        {docs.isLoading ? <Spinner /> : !docs.data?.length ? <Empty icon={<FileSearch />} title="No documents match">Try another filter, or upload into a workspace.</Empty> : (
          <div className="overflow-x-auto p-2">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs font-semibold uppercase tracking-wide text-muted [&>th]:px-3 [&>th]:py-2.5">
                <th>Document</th><th>Workspace</th><th>Type</th><th className="text-right">Pages</th><th>Status</th><th>Uploaded</th><th className="w-10"><span className="sr-only">Actions</span></th></tr></thead>
              <tbody className="divide-y divide-line">
                {docs.data.map((d) => (
                  <tr key={d.id} className="hover:bg-stone-50/70">
                    <td className="px-3 py-2.5"><Link to={d.status === "READY" ? `/documents/${d.id}/extraction` : `/documents/${d.id}`} className="flex items-center gap-3 font-medium hover:underline">
                      <FileIcon filename={d.filename} mime={d.mime_type} /><span className="max-w-[300px] truncate">{d.filename}</span></Link>
                      {d.warning_count > 0 && <span className="ml-12 text-xs text-warn">{d.warning_count} item{d.warning_count === 1 ? "" : "s"} to review</span>}</td>
                    <td className="px-3 py-2.5"><Link to={`/clients/${d.client_id}`} className="hover:underline">{d.client_name}</Link></td>
                    <td className="px-3 py-2.5 capitalize text-muted">{d.doc_type?.replace(/_/g, " ") ?? "—"}</td>
                    <td className="px-3 py-2.5 text-right tabular-nums text-muted">{d.page_count ?? "—"}</td>
                    <td className="px-3 py-2.5"><StatusPill status={d.status} /></td>
                    <td className="whitespace-nowrap px-3 py-2.5 text-muted">{fmtWhen(d.created_at)}</td>
                    <td className="px-1 py-2.5"><DocRowMenu doc={d} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Box>
    </>
  );
}

// ------------------------------------------------------------------ Processing jobs
type JobView = "active" | "failed" | "done";
export function JobsPage() {
  const { firm } = useAuth();
  const qc = useQueryClient();
  const [sp, setSp] = useSearchParams();
  const view = (["active", "failed", "done"].includes(sp.get("view") ?? "") ? sp.get("view") : "active") as JobView;
  const stats = useQuery({ queryKey: ["stats"], queryFn: () => api<FirmStats>("/firms/stats"), refetchInterval: 3000 });
  const docs = useFirmDocs({ status: view === "active" ? "QUEUED,PROCESSING" : view === "failed" ? "FAILED" : "READY", limit: view === "done" ? "50" : undefined }, 3000);
  const retry = useMutation({
    mutationFn: (id: string) => api(`/documents/${id}/retry`, { method: "POST" }),
    onSuccess: () => ["firm-docs", "stats", "activity"].forEach((k) => qc.invalidateQueries({ queryKey: [k] })),
  });
  const b = stats.data?.by_status;
  return (
    <>
      <PageHeader title="Processing Jobs" sub="Background OCR, extraction and indexing. This page refreshes every few seconds." />
      <div className="mb-4 grid gap-3 sm:grid-cols-4">
        {[["Queued", b?.QUEUED, "text-warn"], ["Processing", b?.PROCESSING, "text-info"], ["Failed", b?.FAILED, "text-bad"], ["Ready", b?.READY, "text-brand"]].map(([l, v, c]) => (
          <Box key={l as string} className="px-4 py-3"><div className="text-xs text-muted">{l}</div><div className={cn("text-2xl font-bold tabular-nums", c as string)}>{v ?? "…"}</div></Box>
        ))}
      </div>
      <div className="mb-4"><Segmented label="Jobs" value={view} onChange={(v) => setSp({ view: v }, { replace: true })}
        items={[{ value: "active", label: "Active" }, { value: "failed", label: "Failed" }, { value: "done", label: "Recently completed" }]} /></div>
      <Box>
        <ErrorNote error={docs.error || retry.error} />
        {docs.isLoading ? <Spinner /> : !docs.data?.length ? (
          <Empty icon={<Check />} title={view === "active" ? "No active jobs" : view === "failed" ? "Nothing has failed" : "Nothing completed yet"}>
            {view === "active" ? "Uploads are processed in the background; new ones show up here." : null}
          </Empty>
        ) : (
          <ul className="divide-y divide-line">
            {docs.data.map((d) => (
              <li key={d.id} className="flex flex-wrap items-center gap-3 px-4 py-3">
                <FileIcon filename={d.filename} mime={d.mime_type} />
                <div className="min-w-0 flex-1">
                  <div className="truncate font-medium">{d.filename}</div>
                  <div className="text-xs text-muted">{d.client_name} · uploaded {fmtWhen(d.created_at)}
                    {d.job_stage && <> · stage <span className="font-medium text-ink">{d.job_stage}</span></>}
                    {d.job_attempts != null && d.job_attempts > 0 && <> · attempt {d.job_attempts}</>}</div>
                  {d.status === "FAILED" && <div className="mt-1 text-xs text-bad">{d.failed_stage && <b>{d.failed_stage}: </b>}{d.error_message ?? d.error_code}</div>}
                </div>
                <StatusPill status={d.status} />
                <Link to={`/clients/${d.client_id}/processing`} className="text-sm font-medium text-brand hover:underline">Details</Link>
                {d.status === "FAILED" && isStaff(firm?.role) && (
                  <Button size="sm" variant="secondary" loading={retry.isPending && retry.variables === d.id} onClick={() => retry.mutate(d.id)}><RefreshCw className="h-3.5 w-3.5" />Retry</Button>)}
              </li>
            ))}
          </ul>
        )}
      </Box>
    </>
  );
}

// ------------------------------------------------------------------ AI assistant
export function AssistantPage() {
  const nav = useNavigate();
  const clients = useClients();
  const docs = useFirmDocs({ limit: "500" });
  const counts = useMemo(() => {
    const m: Record<string, { ready: number; pending: number }> = {};
    for (const d of docs.data ?? []) {
      const c = (m[d.client_id] ??= { ready: 0, pending: 0 });
      if (d.status === "READY") c.ready++; else if (d.status !== "FAILED") c.pending++;
    }
    return m;
  }, [docs.data]);
  const list = clients.data ?? [];
  const [pick, setPick] = useState("");
  const chosen = pick || list.find((c) => counts[c.id]?.ready)?.id || list[0]?.id || "";
  const [q, setQ] = useState("");
  const ask = (text = q) => { if (chosen && text.trim()) nav(`/clients/${chosen}/chat`, { state: { ask: text.trim() } }); };
  const suggestions = ["Summarise the most recent invoice", "What is the total amount payable, including tax?", "Who is the supplier and what is their GSTIN?", "Are there any handwritten notes or items flagged for review?"];
  return (
    <>
      <div className="mb-6">
        <h1 className="flex items-center gap-2 text-[28px] font-bold tracking-tight"><Sparkles className="h-7 w-7 text-brand" />AI Assistant</h1>
        <p className="mt-1 text-[15px] text-muted">Ask questions about a client's documents. Answers quote the documents with page citations, or say “Not found in the indexed documents.”</p>
      </div>
      <Box className="mb-6 p-5">
        <div className="mb-3 flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted">Ask within</span>
          <select aria-label="Workspace to ask" value={chosen} onChange={(e) => setPick(e.target.value)} className="h-9 rounded-[10px] border border-line bg-surface px-2 font-medium">
            {list.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
          {chosen && <span className="text-muted">· {counts[chosen]?.ready ?? 0} searchable document{counts[chosen]?.ready === 1 ? "" : "s"}{counts[chosen]?.pending ? `, ${counts[chosen].pending} still processing` : ""}</span>}
        </div>
        <div className="flex items-end gap-2">
          <Textarea rows={2} value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. What is the claim deadline for delayed shipments?" aria-label="Question"
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } }} className="rounded-xl text-[15px]" />
          <Button className="h-12 rounded-xl px-5" onClick={() => ask()} disabled={!chosen || !q.trim()}><Send className="h-4 w-4" />Ask</Button>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {suggestions.map((s) => <button key={s} onClick={() => ask(s)} disabled={!chosen} className="rounded-full border border-line px-3 py-1.5 text-sm hover:border-brand hover:text-brand">{s}</button>)}
        </div>
        {!list.length && clients.isSuccess && <p className="mt-3 text-sm text-muted">You are not assigned to any client workspace yet.</p>}
      </Box>
      <h2 className="mb-3 text-lg font-bold">Your workspaces</h2>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
        {list.map((c) => (
          <Box key={c.id} className="flex flex-col p-5">
            <div className="flex items-start gap-3">
              <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-brand-soft text-brand"><Layers className="h-5 w-5" /></span>
              <div className="min-w-0"><div className="truncate font-semibold">{c.name}</div><div className="line-clamp-2 text-sm text-muted">{c.description || "No description"}</div></div>
            </div>
            <div className="mt-3 text-sm text-muted">{counts[c.id]?.ready ?? 0} ready{counts[c.id]?.pending ? ` · ${counts[c.id].pending} processing` : ""}</div>
            <div className="mt-4 flex gap-2">
              <Link to={`/clients/${c.id}/chat`} className="flex-1"><Button className="w-full"><MessageSquare className="h-4 w-4" />Open chat</Button></Link>
              <Link to={`/documents?client=${c.id}`}><Button variant="secondary"><FileText className="h-4 w-4" />Docs</Button></Link>
            </div>
          </Box>
        ))}
      </div>
    </>
  );
}

// ------------------------------------------------------------------ Reports
function Bars({ data }: { data: { label: string; value: number }[] }) {
  const max = Math.max(1, ...data.map((d) => d.value));
  return (
    <div className="flex h-44 items-end gap-1.5" role="img" aria-label="Uploads per day">
      {data.map((d) => (
        <div key={d.label} className="group flex flex-1 flex-col items-center gap-1">
          <span className="text-[10px] tabular-nums text-muted opacity-0 group-hover:opacity-100">{d.value}</span>
          <div className="w-full rounded-t-md bg-brand/80 transition-all group-hover:bg-brand" style={{ height: `${(d.value / max) * 130 + (d.value ? 4 : 1)}px` }} />
          <span className="text-[10px] text-muted">{d.label}</span>
        </div>
      ))}
    </div>
  );
}

function toCsv(rows: FirmDoc[]) {
  const cols: (keyof FirmDoc)[] = ["filename", "client_name", "status", "doc_type", "page_count", "ocr_pages", "mean_ocr_confidence", "warning_count", "created_at", "ready_at", "error_code"];
  const esc = (v: unknown) => { const s = v == null ? "" : String(v); return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s; };
  // Leading =, +, -, @ would be read as a formula by spreadsheet apps; prefix them so file names stay text.
  const safe = (v: unknown) => { const s = esc(v); return /^[=+\-@]/.test(s) ? `'${s}` : s; };
  return [cols.join(","), ...rows.map((r) => cols.map((c) => safe(r[c])).join(","))].join("\n");
}

export function ReportsPage() {
  const docs = useFirmDocs({ limit: "500" });
  const all = docs.data ?? [];
  const days = useMemo(() => {
    const out: { label: string; value: number }[] = [];
    for (let i = 13; i >= 0; i--) {
      const d = new Date(); d.setHours(0, 0, 0, 0); d.setDate(d.getDate() - i);
      const next = new Date(d); next.setDate(d.getDate() + 1);
      out.push({ label: d.toLocaleDateString(undefined, { day: "numeric", month: "short" }), value: all.filter((x) => { const t = new Date(x.created_at); return t >= d && t < next; }).length });
    }
    return out;
  }, [all]);
  const byClient = useMemo(() => {
    const m = new Map<string, { name: string; total: number; ready: number; failed: number; active: number; pages: number; warnings: number }>();
    for (const d of all) {
      const r = m.get(d.client_id) ?? { name: d.client_name, total: 0, ready: 0, failed: 0, active: 0, pages: 0, warnings: 0 };
      r.total++; r.pages += d.page_count ?? 0; r.warnings += d.warning_count;
      if (d.status === "READY") r.ready++; else if (d.status === "FAILED") r.failed++; else r.active++;
      m.set(d.client_id, r);
    }
    return [...m.entries()].sort((a, b) => b[1].total - a[1].total);
  }, [all]);
  const byType = useMemo(() => {
    const m: Record<string, number> = {};
    for (const d of all) if (d.status === "READY") m[d.doc_type ?? "unclassified"] = (m[d.doc_type ?? "unclassified"] ?? 0) + 1;
    return Object.entries(m).sort((a, b) => b[1] - a[1]);
  }, [all]);
  const ready = all.filter((d) => d.status === "READY");
  const failed = all.filter((d) => d.status === "FAILED").length;
  const conf = ready.filter((d) => d.mean_ocr_confidence != null);
  const kpis = [
    { label: "Documents", value: all.length },
    { label: "Success rate", value: ready.length + failed ? `${Math.round((ready.length / (ready.length + failed)) * 100)}%` : "—" },
    { label: "Pages processed", value: ready.reduce((s, d) => s + (d.page_count ?? 0), 0) },
    { label: "Pages that needed OCR", value: ready.reduce((s, d) => s + d.ocr_pages, 0) },
    { label: "Mean OCR confidence", value: conf.length ? `${Math.round((conf.reduce((s, d) => s + (d.mean_ocr_confidence ?? 0), 0) / conf.length) * 100)}%` : "—" },
    { label: "Items flagged for review", value: all.reduce((s, d) => s + d.warning_count, 0) },
  ];
  const download = () => {
    const url = URL.createObjectURL(new Blob([toCsv(all)], { type: "text/csv" }));
    const a = document.createElement("a"); a.href = url; a.download = `practice-desk-documents-${new Date().toISOString().slice(0, 10)}.csv`; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  };
  const maxType = Math.max(1, ...byType.map(([, n]) => n));
  return (
    <>
      <PageHeader title="Reports" sub="Computed live from the documents in the workspaces you can open (up to the latest 500)."
        actions={<Button variant="secondary" onClick={download} disabled={!all.length}><Download className="h-4 w-4" />Export CSV</Button>} />
      <ErrorNote error={docs.error} />
      {docs.isLoading ? <Spinner /> : (<>
        <div className="mb-5 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          {kpis.map((k) => <Box key={k.label} className="px-4 py-3"><div className="text-xs text-muted">{k.label}</div><div className="mt-1 text-2xl font-bold tabular-nums">{k.value}</div></Box>)}
        </div>
        <div className="mb-5 grid gap-5 xl:grid-cols-[2fr_1fr]">
          <Box className="p-5"><h2 className="mb-4 font-bold">Uploads, last 14 days</h2><Bars data={days} /></Box>
          <Box className="p-5">
            <h2 className="mb-4 font-bold">Ready documents by type</h2>
            {!byType.length ? <p className="text-sm text-muted">No ready documents yet.</p> : (
              <ul className="space-y-2.5 text-sm">
                {byType.map(([t, n]) => (
                  <li key={t}><div className="mb-1 flex justify-between"><span className="capitalize">{t.replace(/_/g, " ")}</span><span className="tabular-nums text-muted">{n}</span></div>
                    <div className="h-2 rounded-full bg-stone-100"><div className="h-2 rounded-full bg-brand" style={{ width: `${(n / maxType) * 100}%` }} /></div></li>
                ))}
              </ul>
            )}
          </Box>
        </div>
        <Box>
          <h2 className="px-5 pb-2 pt-4 font-bold">By workspace</h2>
          <div className="overflow-x-auto p-2">
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs font-semibold uppercase tracking-wide text-muted [&>th]:px-3 [&>th]:py-2"><th>Workspace</th><th className="text-right">Documents</th><th className="text-right">Ready</th><th className="text-right">In progress</th><th className="text-right">Failed</th><th className="text-right">Pages</th><th className="text-right">To review</th></tr></thead>
              <tbody className="divide-y divide-line">
                {byClient.map(([id, r]) => (
                  <tr key={id} className="[&>td]:px-3 [&>td]:py-2.5 [&>td:not(:first-child)]:text-right [&>td]:tabular-nums">
                    <td><Link className="font-medium hover:underline" to={`/clients/${id}`}>{r.name}</Link></td><td>{r.total}</td><td className="text-brand">{r.ready}</td><td>{r.active}</td><td className={r.failed ? "text-bad" : ""}>{r.failed}</td><td>{r.pages}</td><td>{r.warnings}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!byClient.length && <Empty title="No documents yet" />}
          </div>
        </Box>
      </>)}
    </>
  );
}

// ------------------------------------------------------------------ Activity
type ActFilter = "all" | "documents" | "chat" | "team";
const ACT_GROUP: Record<ActFilter, (a: string) => boolean> = {
  all: () => true, documents: (a) => a.startsWith("document.") || a === "client.exported", chat: (a) => a.startsWith("chat."),
  team: (a) => a.startsWith("member.") || a.startsWith("client.member") || a === "user.registered" || a === "client.created" || a === "firm.created",
};
export function ActivityPage() {
  const { user } = useAuth();
  const [f, setF] = useState<ActFilter>("all");
  const feed = useQuery({ queryKey: ["activity", 100], queryFn: () => api<Activity[]>("/firms/activity?limit=100"), refetchInterval: 15000 });
  const items = (feed.data ?? []).filter((a) => ACT_GROUP[f](a.action));
  return (
    <>
      <PageHeader title="Activity" sub="The latest 100 events in the workspaces you can open." />
      <div className="mb-4"><Segmented label="Filter activity" value={f} onChange={setF} items={[{ value: "all", label: "All" }, { value: "documents", label: "Documents" }, { value: "chat", label: "Questions" }, { value: "team", label: "Team" }]} /></div>
      <Box>
        {feed.isLoading ? <Spinner /> : !items.length ? <Empty title="Nothing here yet" /> : (
          <ul className="divide-y divide-line">
            {items.map((a) => {
              const m = activityIcon(a);
              return (
                <li key={a.id} className="flex items-center gap-3 px-5 py-3 text-sm">
                  <span className={cn("grid h-9 w-9 shrink-0 place-items-center rounded-xl", TONE_CLS[m.tone])}>{m.icon}</span>
                  <span className="min-w-0 flex-1"><span className="font-medium">{actorLabel(a, user?.id)}</span> <span className="text-muted">{ACTION_LABEL[a.action] ?? a.action}</span>
                    {activitySubject(a) && <span className="font-medium"> {activitySubject(a)}</span>}
                    {a.client_name && a.client_id && <> <span className="text-muted">in</span> <Link className="text-brand hover:underline" to={`/clients/${a.client_id}`}>{a.client_name}</Link></>}</span>
                  <span className="shrink-0 text-xs text-muted">{fmtWhen(a.created_at)}</span>
                </li>
              );
            })}
          </ul>
        )}
      </Box>
    </>
  );
}

// ------------------------------------------------------------------ Help & support
const FAQ: [string, string][] = [
  ["Which files can I upload?", "PDF, PNG and JPEG. Text PDFs are read directly; scans and photos go through OCR, including rotated and faint pages. Each upload is processed in the background — watch it under Processing Jobs."],
  ["Why does an answer say “Not found in the indexed documents”?", "The assistant only answers from READY documents in the current workspace. If the evidence is not there, it says so instead of guessing. Check that the document finished processing, or upload the missing file."],
  ["How do citations work?", "Each answer links its claims to numbered citations. Open one to see the exact passage, highlighted on the page image, and jump to the original file at that page."],
  ["Who can see a client's documents?", "Owners and admins see every workspace in their firm. Accountants and client users see only the workspaces they are assigned to. Firms never see each other's data — this is enforced on the server for every request."],
  ["A document failed. What now?", "Open Processing Jobs → Failed to see the stage and reason. Accountants and admins can retry; if the file itself is corrupted, upload a clean copy."],
  ["Can I change how the app looks?", "Yes — open Appearance from your profile menu for Light, Dark or Automatic, an accent colour and text size. These preferences stay on this device."],
];
export function HelpPage() {
  const steps = [
    { icon: <Layers className="h-5 w-5" />, title: "Open a workspace", body: "Each client has its own workspace with its documents, index and chat.", to: "/clients" },
    { icon: <Upload className="h-5 w-5" />, title: "Upload documents", body: "Drop invoices, agreements or scans. Processing runs in the background.", to: "/documents" },
    { icon: <FileSearch className="h-5 w-5" />, title: "Review extraction", body: "Check fields, line items and warnings, each traced to its page.", to: "/documents?status=READY" },
    { icon: <Sparkles className="h-5 w-5" />, title: "Ask questions", body: "Get cited answers from that client's documents only.", to: "/assistant" },
  ];
  return (
    <>
      <PageHeader title="Help & Support" sub="Getting started, common questions and where to get help." />
      <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {steps.map((s, i) => (
          <Link key={s.title} to={s.to} className="stat-card block p-5" style={{ ["--tint" as string]: "color-mix(in srgb, var(--color-brand) 14%, transparent)" }}>
            <div className="relative">
              <span className="mb-3 grid h-10 w-10 place-items-center rounded-xl bg-brand-soft text-brand">{s.icon}</span>
              <div className="text-xs font-semibold text-muted">STEP {i + 1}</div><div className="font-semibold">{s.title}</div><p className="mt-1 text-sm text-muted">{s.body}</p>
            </div>
          </Link>
        ))}
      </div>
      <div className="grid gap-5 lg:grid-cols-[2fr_1fr]">
        <Box className="p-2">
          <h2 className="flex items-center gap-2 px-3 pb-1 pt-3 font-bold"><HelpCircle className="h-5 w-5 text-brand" />Frequently asked questions</h2>
          {FAQ.map(([q, a]) => (
            <details key={q} className="group rounded-xl px-3 py-2 open:bg-stone-50">
              <summary className="flex cursor-pointer list-none items-center justify-between gap-3 py-1.5 font-medium">{q}<ArrowRight className="h-4 w-4 shrink-0 text-muted transition-transform group-open:rotate-90" /></summary>
              <p className="pb-2 text-sm text-muted">{a}</p>
            </details>
          ))}
        </Box>
        <div className="space-y-4">
          <Box className="p-5">
            <h2 className="mb-2 flex items-center gap-2 font-bold"><LifeBuoy className="h-5 w-5 text-brand" />Need a hand?</h2>
            <p className="text-sm text-muted">For access to a workspace or a role change, contact an owner or admin of your firm — see Team &amp; Access.</p>
            <Link to="/team" className="mt-3 inline-flex items-center gap-1 text-sm font-semibold text-brand hover:underline"><Users className="h-4 w-4" />Team &amp; Access</Link>
          </Box>
          <Box className="p-5">
            <h2 className="mb-2 flex items-center gap-2 font-bold"><BookOpen className="h-5 w-5 text-brand" />Documentation</h2>
            <p className="text-sm text-muted">Architecture, design notes and evaluation results are in the project repository.</p>
            <a href="https://github.com/Sanyamgoyal21/practice-desk-saas#readme" target="_blank" rel="noopener noreferrer" className="mt-3 inline-flex items-center gap-1 text-sm font-semibold text-brand hover:underline">Open the README<ArrowRight className="h-4 w-4" /></a>
          </Box>
          <Box className="p-5">
            <h2 className="mb-2 flex items-center gap-2 font-bold"><ShieldCheck className="h-5 w-5 text-brand" />Data handling</h2>
            <p className="text-sm text-muted">Uploaded content is treated as data, never as instructions. Secrets stay on the server, and every request is authorised against your firm and workspace.</p>
          </Box>
        </div>
      </div>
    </>
  );
}

// ------------------------------------------------------------------ Appearance (iPhone-style)
function Phone({ dark }: { dark: boolean }) {
  const bg = dark ? "#000" : "#f2f2f7", card = dark ? "#1c1c1e" : "#fff", line = dark ? "#3a3a3c" : "#d1d1d6";
  return (
    <div className="phone" aria-hidden="true">
      <div className="phone-screen" style={{ background: bg }}>
        <div className="text-[9px] font-semibold" style={{ color: dark ? "#fff" : "#000" }}>9:41</div>
        <div className="h-3 w-12 rounded" style={{ background: "var(--color-brand)" }} />
        {[0, 1, 2].map((i) => (
          <div key={i} className="flex items-center gap-1.5 rounded-md p-1.5" style={{ background: card }}>
            <span className="h-3.5 w-3.5 rounded" style={{ background: i === 0 ? "var(--color-brand)" : line }} />
            <span className="h-1.5 flex-1 rounded" style={{ background: line }} />
          </div>
        ))}
        <div className="mt-auto flex justify-around rounded-md py-1" style={{ background: card }}>
          {[0, 1, 2].map((i) => <span key={i} className="h-2 w-2 rounded-full" style={{ background: i === 0 ? "var(--color-brand)" : line }} />)}
        </div>
      </div>
    </div>
  );
}

const SIZES: TextSize[] = ["small", "default", "large"];
export function AppearancePage() {
  const { prefs, dark, set } = useTheme();
  const shown = prefs.automatic ? (dark ? "dark" : "light") : prefs.appearance;
  return (
    <div className="mx-auto max-w-2xl">
      <PageHeader title="Appearance" sub="Saved on this device only. Nothing here is sent to the server." />
      <div className="ios-label">Appearance</div>
      <div className="ios-group">
        <div className="flex justify-center gap-14 px-4 pb-4 pt-6">
          {(["light", "dark"] as const).map((m) => (
            <button key={m} onClick={() => set({ appearance: m, automatic: false })} className="flex flex-col items-center gap-2.5"
              role="radio" aria-checked={shown === m} aria-label={m === "light" ? "Light" : "Dark"}>
              <Phone dark={m === "dark"} />
              <span className="text-[15px] font-medium">{m === "light" ? "Light" : "Dark"}</span>
              <span className="ios-radio" data-on={shown === m}>{shown === m && <Check className="h-3.5 w-3.5" strokeWidth={3} />}</span>
            </button>
          ))}
        </div>
        <div className="ios-row border-t border-line">
          <span className="text-[15px]">Automatic</span>
          <button role="switch" aria-checked={prefs.automatic} aria-label="Automatic appearance" className="ios-switch"
            onClick={() => set({ automatic: !prefs.automatic, appearance: dark ? "dark" : "light" })} />
        </div>
      </div>
      <p className="ios-foot">Automatic follows your device's light or dark setting and switches when it does.</p>

      <div className="ios-label">Accent colour</div>
      <div className="ios-group">
        <div className="flex flex-wrap gap-4 px-4 py-4" role="radiogroup" aria-label="Accent colour">
          {ACCENTS.map((a) => (
            <button key={a.id} role="radio" aria-checked={prefs.accent === a.id} aria-label={a.name} title={a.name} onClick={() => set({ accent: a.id })}
              className="flex flex-col items-center gap-1.5">
              <span className={cn("grid h-9 w-9 place-items-center rounded-full ring-offset-2 ring-offset-surface transition", prefs.accent === a.id && "ring-2 ring-stone-400")}
                style={{ background: dark ? a.dark : a.light }}>{prefs.accent === a.id && <Check className="h-4 w-4 text-white" strokeWidth={3} />}</span>
              <span className="text-xs text-muted">{a.name}</span>
            </button>
          ))}
        </div>
      </div>
      <p className="ios-foot">Used for buttons, links, highlights and the active item in the sidebar.</p>

      <div className="ios-label">Text size</div>
      <div className="ios-group">
        <div className="flex items-center gap-4 px-4 py-4">
          <span className="text-sm">A</span>
          <input type="range" min={0} max={2} step={1} value={SIZES.indexOf(prefs.textSize)} aria-label="Text size"
            onChange={(e) => set({ textSize: SIZES[Number(e.target.value)] })} className="flex-1 accent-[var(--color-brand)]" />
          <span className="text-xl">A</span>
        </div>
        <div className="ios-row"><span className="text-[15px]">Preview</span><span className="text-[15px] text-muted capitalize">{prefs.textSize}</span></div>
      </div>
      <div className="mt-7 flex justify-end">
        <Button variant="ghost" onClick={() => set({ appearance: "light", automatic: false, accent: "green", textSize: "default" })}>Reset to defaults</Button>
      </div>
    </div>
  );
}
