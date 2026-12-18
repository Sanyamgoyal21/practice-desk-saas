import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileText, FolderPlus, MessageSquare, Upload, UserMinus, UserPlus } from "lucide-react";
import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { api } from "../api/client";
import type { Activity, Client, ClientDetail, Member } from "../api/types";
import { ClientNav } from "../components/ClientNav";
import { Badge, Button, Card, CardHeader, Empty, ErrorNote, fmtDate, Input, Label, PageHeader, Select, Spinner, StatusBadge, Table, Textarea } from "../components/ui";
import { isAdmin, isStaff, useAuth } from "../lib/auth";

const ACTION_LABEL: Record<string, string> = {
  "document.uploaded": "uploaded", "document.duplicate_upload": "re-uploaded (duplicate)", "document.retried": "retried processing of",
  "document.deleted": "deleted", "chat.asked": "asked a question", "client.created": "created workspace", "client.member_added": "assigned a member",
  "client.member_removed": "removed a member", "member.invited": "invited", "member.role_changed": "changed a role", "document.exported": "exported",
  "client.exported": "exported workspace data", "user.registered": "joined", "firm.created": "created the firm",
};

export function ActivityList({ items }: { items: Activity[] }) {
  if (!items.length) return <Empty title="No activity yet" />;
  return (
    <ul className="divide-y divide-line">
      {items.map((a) => (
        <li key={a.id} className="flex items-center justify-between gap-3 px-4 py-2 text-sm">
          <span>
            <span className="text-muted">Someone</span> {ACTION_LABEL[a.action] ?? a.action}
            {a.detail?.filename && <span className="font-medium"> {a.detail.filename}</span>}
            {a.detail?.name && <span className="font-medium"> {a.detail.name}</span>}
          </span>
          <span className="shrink-0 text-xs text-muted">{fmtDate(a.created_at)}</span>
        </li>
      ))}
    </ul>
  );
}

export function DashboardPage() {
  const { firm, user } = useAuth();
  const stats = useQuery({ queryKey: ["stats"], queryFn: () => api("/firms/stats"), refetchInterval: 5000 });
  const activity = useQuery({ queryKey: ["activity"], queryFn: () => api<Activity[]>("/firms/activity?limit=15") });
  const s = stats.data;
  const tiles = s ? [
    { label: "Client workspaces", value: s.clients },
    { label: "Documents ready", value: s.by_status.READY },
    { label: "In progress", value: s.by_status.QUEUED + s.by_status.PROCESSING },
    { label: "Failed", value: s.by_status.FAILED, bad: s.by_status.FAILED > 0 },
  ] : [];
  return (
    <>
      <PageHeader title={`Good to see you, ${user?.full_name.split(" ")[0]}`} sub={`${firm?.name} · figures cover only the workspaces you can access`}
        actions={isAdmin(firm?.role) && <Link to="/clients?new=1"><Button><FolderPlus className="h-4 w-4" />New workspace</Button></Link>} />
      {stats.isLoading ? <Spinner /> : (
        <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-4">
          {tiles.map((t) => (
            <Card key={t.label} className="px-4 py-3">
              <div className="text-xs text-muted">{t.label}</div>
              <div className={"mt-1 text-2xl font-semibold tabular-nums " + (t.bad ? "text-bad" : "")}>{t.value}</div>
            </Card>
          ))}
        </div>
      )}
      <div className="grid gap-4 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <CardHeader title="Recent uploads" />
          {s?.recent_uploads?.length ? (
            <Table head={["Document", "Workspace", "Status", "Uploaded"]}>
              {s.recent_uploads.map((d: any) => (
                <tr key={d.id} className="hover:bg-stone-50">
                  <td className="px-3 py-2"><Link className="hover:underline" to={`/documents/${d.id}/extraction`}>{d.filename}</Link></td>
                  <td className="px-3 py-2"><Link className="text-muted hover:underline" to={`/clients/${d.client_id}`}>{d.client_name}</Link></td>
                  <td className="px-3 py-2"><StatusBadge status={d.status} /></td>
                  <td className="px-3 py-2 text-muted">{fmtDate(d.created_at)}</td>
                </tr>
              ))}
            </Table>
          ) : <Empty icon={<FileText />} title="No documents yet">Open a client workspace and upload invoices, agreements or scans.</Empty>}
        </Card>
        <Card className="lg:col-span-2">
          <CardHeader title="Activity" />
          <ActivityList items={activity.data ?? []} />
        </Card>
      </div>
    </>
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
  return (
    <>
      <PageHeader title="Client workspaces" sub="Each workspace has its own documents, index and chat. You only see the ones you are assigned to."
        actions={isAdmin(firm?.role) && <Button onClick={() => setOpen(!open)}><FolderPlus className="h-4 w-4" />New workspace</Button>} />
      {open && (
        <Card className="mb-4 p-4">
          <form className="grid gap-3 md:grid-cols-3" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
            <div><Label>Client name</Label><Input required value={name} onChange={(e) => setName(e.target.value)} /></div>
            <div className="md:col-span-2"><Label hint="(optional)">Description</Label><Input value={desc} onChange={(e) => setDesc(e.target.value)} /></div>
            <div className="md:col-span-3 flex items-center gap-2"><Button type="submit" loading={create.isPending}>Create workspace</Button><ErrorNote error={create.error} /></div>
          </form>
        </Card>
      )}
      <Input className="mb-3 max-w-xs" placeholder="Filter workspaces" value={q} onChange={(e) => setQ(e.target.value)} />
      <Card>
        {clients.isLoading ? <Spinner /> : list.length === 0 ? <Empty icon={<FolderPlus />} title="No workspaces">{isAdmin(firm?.role) ? "Create one to start uploading." : "Ask a firm admin to assign you to a client."}</Empty> : (
          <Table head={["Workspace", "Description", "Created", ""]}>
            {list.map((c) => (
              <tr key={c.id} className="hover:bg-stone-50">
                <td className="px-3 py-2 font-medium"><Link to={`/clients/${c.id}`} className="hover:underline">{c.name}</Link></td>
                <td className="px-3 py-2 text-muted">{c.description || "—"}</td>
                <td className="px-3 py-2 text-muted">{fmtDate(c.created_at)}</td>
                <td className="px-3 py-2 text-right"><Link to={`/clients/${c.id}/chat`}><Button size="sm" variant="secondary"><MessageSquare className="h-3.5 w-3.5" />Ask</Button></Link></td>
              </tr>
            ))}
          </Table>
        )}
      </Card>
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
            <div className="grid grid-cols-4 gap-3">
              {["READY", "QUEUED", "PROCESSING", "FAILED"].map((k) => (
                <Card key={k} className="px-4 py-3"><div className="text-xs text-muted">{k.toLowerCase()}</div><div className="mt-1 text-2xl font-semibold tabular-nums">{counts[k] ?? 0}</div></Card>
              ))}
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
