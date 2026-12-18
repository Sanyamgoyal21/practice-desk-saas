import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, ArrowDown, ArrowRight, ArrowUp, BarChart3, CheckCircle2, Clock, FileImage, FileText, Layers, Loader2, Minus, MoreVertical, Plus, RefreshCw, Users, XCircle, Zap } from "lucide-react";
import type { ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";
import { api, openOriginal } from "../api/client";
import type { Activity, DocStatus, FirmStats } from "../api/types";
import { cn, ErrorNote, Spinner } from "../components/ui";
import { ACTION_LABEL, activityIcon, activitySubject, actorLabel, TONE_CLS, usePopover } from "../lib/activity";
import { isAdmin, isStaff, useAuth } from "../lib/auth";

export const fmtWhen = (s: string) => new Date(s).toLocaleString(undefined, { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });

export function DateTime({ iso }: { iso: string }) {
  const d = new Date(iso);
  return <time dateTime={iso} title={d.toLocaleString()}>{d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" })}<br />
    {d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" })}</time>;
}

export function FileIcon({ filename, mime }: { filename: string; mime?: string }) {
  const img = mime ? mime.startsWith("image/") : /\.(png|jpe?g)$/i.test(filename);
  return img ? (
    <span className="grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-brand-soft text-brand"><FileImage className="h-[18px] w-[18px]" /></span>
  ) : (
    <span className="relative grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-bad-soft text-bad">
      <FileText className="h-[18px] w-[18px]" /><span className="absolute -bottom-1 rounded bg-bad px-[3px] text-[8px] font-bold leading-[11px] text-white">PDF</span>
    </span>
  );
}

export function StatusPill({ status }: { status: DocStatus | string }) {
  const m: Record<string, { cls: string; icon: ReactNode }> = {
    READY: { cls: "bg-brand-soft text-brand", icon: <CheckCircle2 className="h-3.5 w-3.5" /> },
    FAILED: { cls: "bg-bad-soft text-bad", icon: <XCircle className="h-3.5 w-3.5" /> },
    PROCESSING: { cls: "bg-info-soft text-info", icon: <Loader2 className="h-3.5 w-3.5 animate-spin" /> },
    QUEUED: { cls: "bg-warn-soft text-warn", icon: <Clock className="h-3.5 w-3.5" /> },
  };
  const s = m[status] ?? m.QUEUED;
  return <span className={cn("inline-flex items-center gap-1 rounded-full px-2.5 py-1 text-xs font-bold tracking-wide", s.cls)}>{s.icon}{status}</span>;
}

/** The ⋮ menu on a document row. Every action calls the real API; the server re-checks permissions. */
export function DocRowMenu({ doc }: { doc: { id: string; client_id: string; filename: string; status: string } }) {
  const { firm } = useAuth();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [open, setOpen, ref] = usePopover<HTMLDivElement>();
  const refresh = () => ["stats", "firm-docs", "activity", "documents"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
  const retry = useMutation({ mutationFn: () => api(`/documents/${doc.id}/retry`, { method: "POST" }), onSuccess: refresh });
  const del = useMutation({ mutationFn: () => api(`/documents/${doc.id}`, { method: "DELETE" }), onSuccess: refresh });
  const go = (to: string) => { setOpen(false); nav(to); };
  return (
    <div className="relative" ref={ref}>
      <button aria-label={`Actions for ${doc.filename}`} aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen(!open)}
        className="grid h-8 w-8 place-items-center rounded-full text-muted hover:bg-stone-100 hover:text-ink">
        {retry.isPending || del.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <MoreVertical className="h-[18px] w-[18px]" />}
      </button>
      {open && (
        <div className="menu-pop right-0 top-9" role="menu">
          <button role="menuitem" className="menu-item" disabled={doc.status !== "READY"} onClick={() => go(`/documents/${doc.id}/extraction`)}>
            <FileText className="h-4 w-4" />Extracted data{doc.status !== "READY" && <span className="ml-auto text-xs text-muted">not ready</span>}</button>
          <button role="menuitem" className="menu-item" onClick={() => go(`/documents/${doc.id}`)}><FileImage className="h-4 w-4" />Page viewer</button>
          <button role="menuitem" className="menu-item" onClick={() => { setOpen(false); openOriginal(doc.id); }}><ArrowRight className="h-4 w-4" />Open original</button>
          <button role="menuitem" className="menu-item" onClick={() => go(`/clients/${doc.client_id}/chat`)}><Zap className="h-4 w-4" />Ask in this workspace</button>
          <button role="menuitem" className="menu-item" onClick={() => go(`/clients/${doc.client_id}/processing`)}><RefreshCw className="h-4 w-4" />Processing details</button>
          {isStaff(firm?.role) && doc.status === "FAILED" && (
            <button role="menuitem" className="menu-item text-brand" onClick={() => { setOpen(false); retry.mutate(); }}><RefreshCw className="h-4 w-4" />Retry processing</button>)}
          {isAdmin(firm?.role) && (<>
            <div className="my-1 border-t border-line" />
            <button role="menuitem" className="menu-item text-bad" onClick={() => { setOpen(false); if (confirm(`Delete ${doc.filename}? Its pages, extraction and index entries are removed.`)) del.mutate(); }}>
              <XCircle className="h-4 w-4" />Delete document</button>
          </>)}
        </div>
      )}
      {(retry.error || del.error) && <div className="absolute right-0 top-9 z-30 w-64"><ErrorNote error={retry.error || del.error} /></div>}
    </div>
  );
}

type Tone = "green" | "teal" | "amber" | "red";
const TINT: Record<Tone, { tint: string; icon: string }> = {
  green: { tint: "color-mix(in srgb, var(--color-brand) 22%, transparent)", icon: "bg-brand-soft text-brand" },
  teal: { tint: "color-mix(in srgb, #14b8a6 22%, transparent)", icon: "bg-[color-mix(in_srgb,#14b8a6_16%,var(--color-surface))] text-[#0f9488] dark:text-[#5eead4]" },
  amber: { tint: "color-mix(in srgb, #f59e0b 26%, transparent)", icon: "bg-warn-soft text-[#e08a00]" },
  red: { tint: "color-mix(in srgb, #ef4444 22%, transparent)", icon: "bg-bad-soft text-bad" },
};

function Trend({ dir, tone, children }: { dir: "up" | "down" | "flat"; tone: "good" | "bad" | "neutral"; children: ReactNode }) {
  return (
    <span className={cn("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[13px] font-semibold",
      tone === "good" && "bg-brand-soft text-brand", tone === "bad" && "bg-bad-soft text-bad", tone === "neutral" && "text-muted")}>
      {dir === "up" ? <ArrowUp className="h-3.5 w-3.5" /> : dir === "down" ? <ArrowDown className="h-3.5 w-3.5" /> : <Minus className="h-3.5 w-3.5" />}{children}
    </span>
  );
}

function StatCard({ tone, icon, label, value, trend, to }: { tone: Tone; icon: ReactNode; label: string; value: number; trend: ReactNode; to: string }) {
  return (
    <Link to={to} className="stat-card block p-5" style={{ ["--tint" as string]: TINT[tone].tint }}>
      <div className="relative flex items-center gap-4">
        <span className={cn("grid h-16 w-16 shrink-0 place-items-center rounded-2xl", TINT[tone].icon)}>{icon}</span>
        <div className="min-w-0">
          <div className="text-[15px] font-semibold">{label}</div>
          <div className="text-[32px] font-bold leading-tight tabular-nums">{value}</div>
          <div className="mt-0.5">{trend}</div>
        </div>
      </div>
    </Link>
  );
}

/** Week-over-week wording computed from real counts; nothing is invented when there is no history. */
function weekTrend(cur: number, prev: number, goodWhenUp: boolean) {
  if (cur === prev) return <Trend dir="flat" tone="neutral">{cur === 0 ? "No change this week" : `${cur} this week, same as last`}</Trend>;
  const up = cur > prev;
  const tone = up === goodWhenUp ? "good" : "bad";
  const text = prev === 0 ? `+${cur} this week` : `${up ? "+" : "−"}${Math.round((Math.abs(cur - prev) / prev) * 100)}% from last week`;
  return <Trend dir={up ? "up" : "down"} tone={tone}>{text}</Trend>;
}

function Donut({ parts, total }: { parts: { value: number; color: string }[]; total: number }) {
  const r = 52, c = 2 * Math.PI * r;
  let offset = 0;
  return (
    <svg viewBox="0 0 140 140" className="h-36 w-36 shrink-0 -rotate-90" role="img" aria-label={`${total} documents`}>
      <circle cx="70" cy="70" r={r} fill="none" stroke="var(--color-stone-100)" strokeWidth="18" />
      {total > 0 && parts.filter((p) => p.value > 0).map((p, i) => {
        const len = (p.value / total) * c;
        const el = <circle key={i} cx="70" cy="70" r={r} fill="none" stroke={p.color} strokeWidth="18" strokeDasharray={`${len} ${c - len}`} strokeDashoffset={-offset} />;
        offset += len;
        return el;
      })}
      <g className="rotate-90" style={{ transformOrigin: "70px 70px" }}>
        <text x="70" y="70" textAnchor="middle" className="fill-ink text-[28px] font-bold">{total}</text>
        <text x="70" y="90" textAnchor="middle" className="fill-muted text-[12px]">Documents</text>
      </g>
    </svg>
  );
}

function Panel({ title, icon, action, children, className }: { title: string; icon: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cn("rounded-2xl border border-line bg-surface shadow-[0_1px_2px_rgba(0,0,0,.04)]", className)}>
      <div className="flex items-center justify-between gap-3 px-5 pb-3 pt-4">
        <h2 className="flex items-center gap-2.5 text-lg font-bold"><span className="text-brand">{icon}</span>{title}</h2>{action}
      </div>
      {children}
    </section>
  );
}
const ViewAll = ({ to }: { to: string }) => <Link to={to} className="inline-flex items-center gap-1 text-sm font-semibold text-brand hover:underline">View All<ArrowRight className="h-4 w-4" /></Link>;

export function DashboardPage() {
  const { firm, user } = useAuth();
  const stats = useQuery({ queryKey: ["stats"], queryFn: () => api<FirmStats>("/firms/stats"), refetchInterval: 5000 });
  const activity = useQuery({ queryKey: ["activity", 8], queryFn: () => api<Activity[]>("/firms/activity?limit=8"), refetchInterval: 15000 });
  const s = stats.data;
  const first = user?.full_name.split(" ")[0];
  const inProgress = s ? s.by_status.QUEUED + s.by_status.PROCESSING : 0;
  const parts = s ? [
    { key: "Ready", value: s.by_status.READY, color: "#22c55e" },
    { key: "In Progress", value: s.by_status.PROCESSING, color: "#f5b400" },
    { key: "Failed", value: s.by_status.FAILED, color: "#ef4444" },
    { key: "Queued", value: s.by_status.QUEUED, color: "#a1a1aa" },
  ] : [];
  return (
    <>
      <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-[28px] font-bold tracking-tight sm:text-[34px]">Good to see you, <span className="text-brand">{first}</span> <span aria-hidden="true">👋</span></h1>
          <p className="mt-1 text-[15px] text-muted">{firm?.name} <span className="mx-1">•</span> Manage clients, documents and get AI-powered insights</p>
        </div>
        {isAdmin(firm?.role) && (
          <Link to="/clients?new=1" className="inline-flex h-12 items-center gap-2 rounded-xl bg-brand px-6 text-[16px] font-semibold text-on-brand shadow-[0_8px_20px_-8px_var(--color-brand)] hover:brightness-110">
            <Plus className="h-5 w-5" strokeWidth={2.6} />New Workspace</Link>
        )}
      </div>
      <ErrorNote error={stats.error} />
      {!s ? <Spinner /> : (<>
        <div className="mb-6 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard tone="green" to="/clients" icon={<Users className="h-8 w-8" />} label="Client Workspaces" value={s.clients}
            trend={s.trend.clients_7d ? <Trend dir="up" tone="good">+{s.trend.clients_7d} this week</Trend> : <Trend dir="flat" tone="neutral">No new this week</Trend>} />
          <StatCard tone="teal" to="/documents?status=READY" icon={<Layers className="h-8 w-8" />} label="Documents Ready" value={s.by_status.READY}
            trend={weekTrend(s.trend.ready_7d, s.trend.ready_prev_7d, true)} />
          <StatCard tone="amber" to="/jobs" icon={<RefreshCw className={cn("h-8 w-8", inProgress > 0 && "animate-spin [animation-duration:2.5s]")} />} label="In Progress" value={inProgress}
            trend={inProgress ? <Trend dir="flat" tone="neutral">{s.by_status.PROCESSING} processing · {s.by_status.QUEUED} queued</Trend> : <Trend dir="flat" tone="neutral">No active jobs</Trend>} />
          <StatCard tone="red" to="/jobs?view=failed" icon={<AlertTriangle className="h-8 w-8" />} label="Failed" value={s.by_status.FAILED}
            trend={weekTrend(s.trend.failed_7d, s.trend.failed_prev_7d, false)} />
        </div>

        <div className="grid gap-5 xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
          <Panel title="Recent Uploads" icon={<FileText className="h-6 w-6" />} action={<ViewAll to="/documents" />}>
            {s.recent_uploads.length === 0 ? (
              <p className="px-5 pb-6 text-sm text-muted">No documents yet. Open a client workspace and upload invoices, agreements or scans.</p>
            ) : (
              <div className="overflow-x-auto px-3 pb-3">
                <table className="w-full text-sm">
                  <thead><tr className="bg-stone-50 text-left text-[13px] font-semibold text-ink/80 [&>th]:px-3 [&>th]:py-2.5 [&>th:first-child]:rounded-l-xl [&>th:last-child]:rounded-r-xl">
                    <th>Document</th><th>Workspace</th><th>Status</th><th>Uploaded</th><th className="w-10"><span className="sr-only">Actions</span></th></tr></thead>
                  <tbody className="divide-y divide-line">
                    {s.recent_uploads.map((d) => (
                      <tr key={d.id} className="hover:bg-stone-50/70">
                        <td className="px-3 py-2.5"><Link to={d.status === "READY" ? `/documents/${d.id}/extraction` : `/clients/${d.client_id}/processing`} className="flex items-center gap-3 font-medium hover:underline">
                          <FileIcon filename={d.filename} /><span className="max-w-[230px] truncate">{d.filename}</span></Link></td>
                        <td className="max-w-[170px] px-3 py-2.5"><Link className="line-clamp-2 text-ink/80 hover:underline" to={`/clients/${d.client_id}`}>{d.client_name}</Link></td>
                        <td className="px-3 py-2.5"><StatusPill status={d.status} /></td>
                        <td className="whitespace-nowrap px-3 py-2.5 leading-tight text-ink/80"><DateTime iso={d.created_at} /></td>
                        <td className="px-1 py-2.5"><DocRowMenu doc={d} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </Panel>

          <div className="flex flex-col gap-5">
            <Panel title="Activity" icon={<Zap className="h-6 w-6" />} action={<ViewAll to="/activity" />}>
              <ActivityTimeline items={(activity.data ?? []).slice(0, 5)} />
            </Panel>
            <Panel title="Document Overview" icon={<BarChart3 className="h-6 w-6" />} action={<ViewAll to="/reports" />}>
              <div className="flex flex-wrap items-center gap-5 px-5 pb-5">
                <Donut parts={parts} total={s.documents} />
                <ul className="min-w-[170px] flex-1 space-y-3 text-[15px]">
                  {parts.map((p) => (
                    <li key={p.key} className="grid grid-cols-[1fr_auto_52px] items-center gap-2">
                      <span className="flex items-center gap-2.5"><span className="h-3.5 w-3.5 rounded-full" style={{ background: p.color }} />{p.key}</span>
                      <span className="font-semibold tabular-nums">{p.value}</span>
                      <span className="text-right tabular-nums text-muted">{s.documents ? ((p.value / s.documents) * 100).toFixed(1) : "0.0"}%</span>
                    </li>
                  ))}
                </ul>
              </div>
            </Panel>
          </div>
        </div>
      </>)}
    </>
  );
}

export function ActivityTimeline({ items }: { items: Activity[] }) {
  const { user } = useAuth();
  if (!items.length) return <p className="px-5 pb-5 text-sm text-muted">No activity yet.</p>;
  return (
    <ol className="relative px-5 pb-4">
      <span className="absolute bottom-6 left-[27px] top-3 w-px bg-line" aria-hidden="true" />
      {items.map((a) => {
        const m = activityIcon(a);
        return (
          <li key={a.id} className="relative flex items-center gap-3 py-2">
            <span className="relative z-[1] h-2.5 w-2.5 shrink-0 rounded-full bg-brand ring-4 ring-surface" />
            <span className={cn("grid h-9 w-9 shrink-0 place-items-center rounded-xl", TONE_CLS[m.tone])}>{m.icon}</span>
            <span className="min-w-0 flex-1 text-[13px]">
              <span className="block text-muted">{actorLabel(a, user?.id)} {ACTION_LABEL[a.action] ?? a.action}</span>
              {activitySubject(a) && <span className="block truncate font-semibold">{activitySubject(a)}</span>}
            </span>
            <span className="shrink-0 text-right text-xs leading-tight text-muted"><DateTime iso={a.created_at} /></span>
          </li>
        );
      })}
    </ol>
  );
}
