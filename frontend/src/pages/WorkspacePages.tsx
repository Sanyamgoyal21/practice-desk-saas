import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, FileText, FolderPlus, MessageSquare, Plus, RefreshCw, Search, Upload, UserMinus, UserPlus } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Activity, Client, ClientDetail, FirmDoc, Member } from "../api/types";
import { StatCard } from "./DashboardPage";
import { ClientNav } from "../components/ClientNav";
import { Badge, Button, Card, cn, CardHeader, Empty, ErrorNote, fmtDate, Input, Label, PageHeader, Select, Spinner, Table, Textarea } from "../components/ui";
import { ACTION_LABEL, activityIcon, activitySubject, actorLabel, TONE_CLS } from "../lib/activity";
import { isAdmin, isStaff, useAuth } from "../lib/auth";

export function ActivityList({ items }: { items: Activity[] }) {
  const { user } = useAuth();
  if (!items.length) return <Empty title="No activity yet" />;
  return (
    <ul className="divide-y divide-line">
      {items.map((a) => {
        const m = activityIcon(a);
        return (
          <li key={a.id} className="flex items-center gap-3 px-5 py-3 text-sm">
            <span className={cn("grid h-9 w-9 shrink-0 place-items-center rounded-xl", TONE_CLS[m.tone])}>{m.icon}</span>
            <span className="min-w-0 flex-1">
              <span className="block text-muted">{actorLabel(a, user?.id)} {ACTION_LABEL[a.action] ?? a.action}</span>
              {activitySubject(a) && <span className="block truncate font-semibold">{activitySubject(a)}</span>}
            </span>
            <span className="shrink-0 text-xs text-muted">{fmtDate(a.created_at)}</span>
          </li>
        );
      })}
    </ul>
  );
}

export function ClientsPage() {
  const { firm } = useAuth();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [open, setOpen] = useState(new URLSearchParams(location.search).has("new"));
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [q, setQ] = useState("");
  const clients = useQuery({ queryKey: ["clients"], queryFn: () => api<Client[]>("/clients") });
  const create = useMutation({
    mutationFn: () => api<Client>("/clients", { body: { name, description: desc } }),
    onSuccess: (c) => { qc.invalidateQueries({ queryKey: ["clients"] }); nav(`/clients/${c.id}`); },
  });
  const list = (clients.data ?? []).filter((c) => c.name.toLowerCase().includes(q.toLowerCase()));
  const docs = useQuery({ queryKey: ["firm-docs", "limit=500"], queryFn: () => api<FirmDoc[]>("/firms/documents?limit=500") });
  const counts = useMemo(() => {
    const m: Record<string, { ready: number; active: number; failed: number }> = {};
    for (const d of docs.data ?? []) {
      const c = (m[d.client_id] ??= { ready: 0, active: 0, failed: 0 });
      if (d.status === "READY") c.ready++; else if (d.status === "FAILED") c.failed++; else c.active++;
    }
    return m;
  }, [docs.data]);
  return (
    <>
      <PageHeader title="Client Workspaces" sub="Each workspace has its own documents, index and chat. You only see the ones you are assigned to."
        actions={isAdmin(firm?.role) && <Button onClick={() => setOpen(!open)}><Plus className="h-4 w-4" strokeWidth={2.6} />New Workspace</Button>} />
      {open && (
        <Card className="mb-5 p-5">
          <h2 className="mb-3 font-bold">New client workspace</h2>
          <form className="grid gap-3 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
            <div><Label>Client name</Label><Input required value={name} onChange={(e) => setName(e.target.value)} /></div>
            <div className="md:col-span-2"><Label hint="(optional)">Description</Label><Input value={desc} onChange={(e) => setDesc(e.target.value)} /></div>
            <div className="md:col-span-3 flex items-center gap-2"><Button type="submit" loading={create.isPending}>Create workspace</Button><ErrorNote error={create.error} /></div>
          </form>
        </Card>
      )}
      <div className="relative mb-4 max-w-xs">
        <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
        <Input className="pl-10" placeholder="Filter workspaces" aria-label="Filter workspaces" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {clients.isLoading ? <Spinner /> : list.length === 0 ? (
        <Card><Empty icon={<FolderPlus />} title="No workspaces">{isAdmin(firm?.role) ? "Create one to start uploading." : "Ask a firm admin to assign you to a client."}</Empty></Card>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-3">
          {list.map((c) => {
            const n = counts[c.id] ?? { ready: 0, active: 0, failed: 0 };
            return (
              <Card key={c.id} className="flex flex-col p-5 transition-shadow hover:shadow-[0_10px_24px_-12px_rgba(0,0,0,.25)]">
                <Link to={`/clients/${c.id}`} className="flex items-start gap-3">
                  <span className="grid h-12 w-12 shrink-0 place-items-center rounded-2xl bg-brand-soft text-lg font-bold text-brand">{c.name.trim().charAt(0).toUpperCase()}</span>
                  <span className="min-w-0">
                    <span className="block truncate text-[17px] font-bold hover:underline">{c.name}</span>
                    <span className="line-clamp-2 text-sm text-muted">{c.description || "No description"}</span>
                  </span>
                </Link>
                <div className="mt-4 flex flex-wrap gap-2">
                  <Badge tone="good">{docs.data ? n.ready : "…"} ready</Badge>
                  {n.active > 0 && <Badge tone="info">{n.active} processing</Badge>}
                  {n.failed > 0 && <Badge tone="bad">{n.failed} failed</Badge>}
                </div>
                <div className="mb-4 mt-1.5 text-xs text-muted">Created {fmtDate(c.created_at)}</div>
                <div className="mt-auto flex gap-2 border-t border-line pt-4">
                  <Link to={`/clients/${c.id}/chat`} className="flex-1"><Button className="w-full" size="sm"><MessageSquare className="h-3.5 w-3.5" />Ask</Button></Link>
                  <Link to={`/clients/${c.id}/documents`}><Button size="sm" variant="secondary"><FileText className="h-3.5 w-3.5" />Documents</Button></Link>
                  {isStaff(firm?.role) && <Link to={`/clients/${c.id}/upload`}><Button size="sm" variant="secondary" aria-label={`Upload to ${c.name}`}><Upload className="h-3.5 w-3.5" /></Button></Link>}
                </div>
              </Card>
            );
          })}
        </div>
      )}
    </>
  );
}

export function useClient(id: string) {
  return useQuery({ queryKey: ["client", id], queryFn: () => api<ClientDetail>(`/clients/${id}`) });
}

export function ClientHeader({ id, title }: { id: string; title?: string }) {
  const c = useClient(id);
  if (c.error) return <ErrorNote error={c.error} />;
  return (
    <>
      <PageHeader crumbs={<><Link to="/clients" className="hover:underline">Client workspaces</Link> / {c.data?.name}</>} title={title ?? c.data?.name ?? "…"} sub={title ? c.data?.name : c.data?.description} />
      <ClientNav clientId={id} />
    </>
  );
}

export function ClientOverviewPage() {
  const { id = "" } = useParams();
  const { firm } = useAuth();
  const qc = useQueryClient();
  const c = useClient(id);
  const activity = useQuery({ queryKey: ["client-activity", id], queryFn: () => api<Activity[]>(`/clients/${id}/activity`) });
  const [edit, setEdit] = useState(false);
  const [desc, setDesc] = useState("");
  const save = useMutation({
    mutationFn: () => api(`/clients/${id}`, { method: "PATCH", body: { description: desc } }),
    onSuccess: () => { setEdit(false); qc.invalidateQueries({ queryKey: ["client", id] }); },
  });
  const counts = c.data?.document_counts ?? {};
  return (
    <>
      <ClientHeader id={id} />
      {c.isLoading ? <Spinner /> : c.data && (
        <div className="grid gap-4 lg:grid-cols-3">
          <div className="space-y-4 lg:col-span-2">
            <div className="grid gap-4 sm:grid-cols-3">
              <StatCard tone="green" to={`/documents?client=${id}&status=READY`} icon={<CheckCircle2 className="h-7 w-7" />} label="Ready" value={counts.READY ?? 0}
                trend={<span className="text-[13px] text-muted">searchable in Ask</span>} />
              <StatCard tone="amber" to="/jobs" icon={<RefreshCw className="h-7 w-7" />} label="In progress" value={(counts.QUEUED ?? 0) + (counts.PROCESSING ?? 0)}
                trend={<span className="text-[13px] text-muted">{counts.QUEUED ?? 0} queued</span>} />
              <StatCard tone="red" to={`/documents?client=${id}&status=FAILED`} icon={<AlertTriangle className="h-7 w-7" />} label="Failed" value={counts.FAILED ?? 0}
                trend={<span className="text-[13px] text-muted">{counts.FAILED ? "open to retry" : "nothing to fix"}</span>} />
            </div>
            <Card className="p-4">
              <div className="flex flex-wrap gap-2">
                {isStaff(firm?.role) && <Link to={`/clients/${id}/upload`}><Button><Upload className="h-4 w-4" />Upload documents</Button></Link>}
                <Link to={`/clients/${id}/chat`}><Button variant="secondary"><MessageSquare className="h-4 w-4" />Ask about this client</Button></Link>
                <Link to={`/clients/${id}/documents`}><Button variant="secondary"><FileText className="h-4 w-4" />Document library</Button></Link>
              </div>
              <div className="mt-4">
                <div className="mb-1 flex items-center justify-between"><Label>About this workspace</Label>{isAdmin(firm?.role) && !edit && <Button size="sm" variant="ghost" onClick={() => { setDesc(c.data!.description); setEdit(true); }}>Edit</Button>}</div>
                {edit ? (
                  <div className="space-y-2"><Textarea rows={3} value={desc} onChange={(e) => setDesc(e.target.value)} /><div className="flex gap-2"><Button size="sm" onClick={() => save.mutate()} loading={save.isPending}>Save</Button><Button size="sm" variant="ghost" onClick={() => setEdit(false)}>Cancel</Button></div></div>
                ) : <p className="text-sm text-muted">{c.data.description || "No description."}</p>}
              </div>
            </Card>
            <Card><CardHeader title="Workspace activity" /><ActivityList items={activity.data ?? []} /></Card>
          </div>
          <Card>
            <CardHeader title="Members" sub="Who can open this workspace" action={isAdmin(firm?.role) && <Link className="text-sm text-brand hover:underline" to={`/clients/${id}/members`}>Manage</Link>} />
            <ul className="divide-y divide-line">
              {c.data.members.map((m) => (
                <li key={m.user_id} className="flex items-center justify-between px-4 py-2 text-sm"><span>{m.full_name}<br /><span className="text-xs text-muted">{m.email}</span></span><Badge>{m.role.replace("_", " ")}</Badge></li>
              ))}
              {c.data.members.length === 0 && <li className="px-4 py-3 text-sm text-muted">Only firm owners and admins have access.</li>}
            </ul>
          </Card>
        </div>
      )}
    </>
  );
}

export function ClientMembersPage() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  const c = useClient(id);
  const firmMembers = useQuery({ queryKey: ["members"], queryFn: () => api<Member[]>("/firms/members") });
  const [pick, setPick] = useState("");
  const add = useMutation({
    mutationFn: (user_id: string) => api(`/clients/${id}/members`, { body: { user_id } }),
    onSuccess: () => { setPick(""); qc.invalidateQueries({ queryKey: ["client", id] }); qc.invalidateQueries({ queryKey: ["members"] }); },
  });
  const remove = useMutation({
    mutationFn: (user_id: string) => api(`/clients/${id}/members/${user_id}`, { method: "DELETE" }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["client", id] }); qc.invalidateQueries({ queryKey: ["members"] }); },
  });
  const assigned = new Set(c.data?.members.map((m) => m.user_id));
  const candidates = (firmMembers.data ?? []).filter((m) => !assigned.has(m.user_id) && (m.role === "accountant" || m.role === "client_user"));
  return (
    <>
      <ClientHeader id={id} title="Members" />
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title="Assigned to this workspace" sub="Owners and admins always have access. Accountants and client users need an assignment." />
          <Table head={["Name", "Role", ""]}>
            {(c.data?.members ?? []).map((m) => (
              <tr key={m.user_id}>
                <td className="px-3 py-2">{m.full_name}<div className="text-xs text-muted">{m.email}</div></td>
                <td className="px-3 py-2"><Badge>{m.role.replace("_", " ")}</Badge></td>
                <td className="px-3 py-2 text-right"><Button size="sm" variant="ghost" onClick={() => remove.mutate(m.user_id)}><UserMinus className="h-3.5 w-3.5" />Remove</Button></td>
              </tr>
            ))}
          </Table>
          {c.data?.members.length === 0 && <Empty title="Nobody assigned yet" />}
        </Card>
        <Card className="p-4">
          <h2 className="mb-2 text-sm font-semibold">Assign a firm member</h2>
          <Select className="w-full" value={pick} onChange={(e) => setPick(e.target.value)}>
            <option value="">Choose…</option>
            {candidates.map((m) => <option key={m.user_id} value={m.user_id}>{m.full_name} ({m.role.replace("_", " ")})</option>)}
          </Select>
          <Button className="mt-2 w-full" disabled={!pick} loading={add.isPending} onClick={() => add.mutate(pick)}><UserPlus className="h-4 w-4" />Assign</Button>
          <p className="mt-2 text-xs text-muted">A client user can belong to only one client workspace. To add someone new, invite them from Firm settings.</p>
          <div className="mt-2"><ErrorNote error={add.error || remove.error} /></div>
        </Card>
      </div>
    </>
  );
}
