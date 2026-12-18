import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Copy, Mail } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../api/client";
import type { Client, Invitation, Member, Role } from "../api/types";
import { Badge, Button, Card, CardHeader, ErrorNote, fmtDate, Input, Label, PageHeader, Select, Table } from "../components/ui";
import { isAdmin, useAuth } from "../lib/auth";

export function TeamPage() {
  const { firm, user } = useAuth();
  const admin = isAdmin(firm?.role);
  const qc = useQueryClient();
  const members = useQuery({ queryKey: ["members"], queryFn: () => api<Member[]>("/firms/members") });
  const invites = useQuery({ queryKey: ["invitations"], queryFn: () => api<Invitation[]>("/firms/invitations"), enabled: isAdmin(firm?.role) });
  const clients = useQuery({ queryKey: ["clients"], queryFn: () => api<Client[]>("/clients") });
  const [inv, setInv] = useState<{ email: string; role: Role; client_ids: string[] }>({ email: "", role: "accountant", client_ids: [] });
  const [created, setCreated] = useState<Invitation | null>(null);
  const invite = useMutation({
    mutationFn: () => api<Invitation>("/firms/invitations", { body: inv }),
    onSuccess: (r) => { setCreated(r); setInv({ email: "", role: "accountant", client_ids: [] }); qc.invalidateQueries({ queryKey: ["invitations"] }); },
  });
  const role = useMutation({ mutationFn: ({ uid, r }: { uid: string; r: Role }) => api(`/firms/members/${uid}`, { method: "PATCH", body: { role: r } }), onSuccess: () => qc.invalidateQueries({ queryKey: ["members"] }) });
  const remove = useMutation({ mutationFn: (uid: string) => api(`/firms/members/${uid}`, { method: "DELETE" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["members"] }) });
  const link = created?.invite_link ? `${location.origin}${created.invite_link}&email=${encodeURIComponent(created.email)}` : "";
  const clientName = (cid: string) => clients.data?.find((c) => c.id === cid)?.name ?? "—";
  return (
    <>
      <PageHeader title="Team & Access" sub={admin ? "Members, roles and invitations for this firm only." : "People in this firm. Ask an owner or admin to change roles or access."} />
      <div className="grid gap-4 lg:grid-cols-3">
        <div className="space-y-4 lg:col-span-2">
          <Card>
            <CardHeader title="Members" sub="Owners and admins see every client workspace; accountants and client users only those assigned." />
            <Table head={["Member", "Role", "Workspaces", ""]}>
              {(members.data ?? []).map((m) => (
                <tr key={m.user_id}>
                  <td className="px-3 py-2">{m.full_name}{m.user_id === user?.id && <span className="text-muted"> (you)</span>}<div className="text-xs text-muted">{m.email}</div></td>
                  <td className="px-3 py-2">
                    <Select value={m.role} disabled={!admin || m.user_id === user?.id || (m.role === "owner" && firm?.role !== "owner")} onChange={(e) => role.mutate({ uid: m.user_id, r: e.target.value as Role })}>
                      {(["owner", "admin", "accountant", "client_user"] as Role[]).map((r) => <option key={r} value={r} disabled={r === "owner" && firm?.role !== "owner"}>{r.replace("_", " ")}</option>)}
                    </Select>
                  </td>
                  <td className="px-3 py-2 text-xs text-muted">{m.role === "owner" || m.role === "admin" ? "all" : m.client_ids.map(clientName).join(", ") || "none"}</td>
                  <td className="px-3 py-2 text-right">{admin && m.user_id !== user?.id && <Button size="sm" variant="ghost" onClick={() => confirm(`Remove ${m.full_name} from the firm?`) && remove.mutate(m.user_id)}>Remove</Button>}</td>
                </tr>
              ))}
            </Table>
            <div className="p-3"><ErrorNote error={role.error || remove.error} /></div>
          </Card>
          {admin && <Card>
            <CardHeader title="Invitations" />
            <Table head={["Email", "Role", "Expires", "Status"]}>
              {(invites.data ?? []).map((i) => (
                <tr key={i.id}><td className="px-3 py-2">{i.email}</td><td className="px-3 py-2">{i.role.replace("_", " ")}</td><td className="px-3 py-2 text-muted">{fmtDate(i.expires_at)}</td><td className="px-3 py-2">{i.accepted_at ? <Badge tone="good">accepted</Badge> : <Badge>pending</Badge>}</td></tr>
              ))}
            </Table>
          </Card>}
        </div>
        <div className="space-y-4">
          {admin ? <Card className="p-4">
            <h2 className="mb-2 text-sm font-semibold">Invite someone</h2>
            <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); invite.mutate(); }}>
              <div><Label>Email</Label><Input type="email" required value={inv.email} onChange={(e) => setInv({ ...inv, email: e.target.value })} /></div>
              <div><Label>Role</Label>
                <Select className="w-full" value={inv.role} onChange={(e) => setInv({ ...inv, role: e.target.value as Role, client_ids: [] })}>
                  <option value="accountant">Accountant</option><option value="client_user">Client user</option><option value="admin">Admin</option>
                </Select>
              </div>
              {(inv.role === "accountant" || inv.role === "client_user") && (
                <div><Label hint={inv.role === "client_user" ? "(exactly one)" : ""}>Workspaces</Label>
                  <div className="max-h-32 overflow-auto rounded-md border border-line p-2 text-sm">
                    {(clients.data ?? []).map((c) => (
                      <label key={c.id} className="flex items-center gap-2 py-0.5">
                        <input type={inv.role === "client_user" ? "radio" : "checkbox"} name="inv-client" checked={inv.client_ids.includes(c.id)}
                          onChange={(e) => setInv({ ...inv, client_ids: inv.role === "client_user" ? [c.id] : e.target.checked ? [...inv.client_ids, c.id] : inv.client_ids.filter((x) => x !== c.id) })} />{c.name}
                      </label>
                    ))}
                  </div>
                </div>
              )}
              <Button type="submit" className="w-full" loading={invite.isPending}><Mail className="h-4 w-4" />Create invitation</Button>
              <ErrorNote error={invite.error} />
            </form>
            {created && (
              <div className="mt-3 rounded-md border border-brand/30 bg-brand-soft p-2 text-xs">
                <p className="font-medium text-brand">Invitation created. Share this link with {created.email} (shown once):</p>
                <div className="mt-1 flex gap-1"><Input readOnly value={link} className="h-8 text-xs" /><Button size="sm" variant="secondary" aria-label="Copy link" onClick={() => navigator.clipboard.writeText(link)}><Copy className="h-3.5 w-3.5" /></Button></div>
              </div>
            )}
          </Card> : (
            <Card className="p-4 text-sm text-muted">Only firm owners and admins can invite people or change roles.</Card>
          )}
        </div>
      </div>
    </>
  );
}

export function SettingsPage() {
  const { firm, switchFirm } = useAuth();
  const [name, setName] = useState(firm?.name ?? "");
  const members = useQuery({ queryKey: ["members"], queryFn: () => api<Member[]>("/firms/members") });
  const clients = useQuery({ queryKey: ["clients"], queryFn: () => api<Client[]>("/clients") });
  const rename = useMutation({ mutationFn: () => api("/firms/current", { method: "PATCH", body: { name } }), onSuccess: () => switchFirm(firm!.id) });
  return (
    <>
      <PageHeader title="Firm Settings" sub="Settings for this firm. Every firm is a separate tenant; nothing here affects other firms." />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="p-4">
          <h2 className="mb-2 text-sm font-semibold">Firm name</h2>
          <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); rename.mutate(); }}>
            <Input value={name} onChange={(e) => setName(e.target.value)} />
            <Button type="submit" loading={rename.isPending} disabled={!name.trim() || name === firm?.name}>Save</Button>
          </form>
          <div className="mt-2"><ErrorNote error={rename.error} /></div>
        </Card>
        <Card className="p-4 text-sm">
          <h2 className="mb-2 font-semibold">At a glance</h2>
          <dl className="grid grid-cols-[140px_1fr] gap-y-2">
            <dt className="text-muted">Your role</dt><dd className="capitalize">{firm?.role.replace("_", " ")}</dd>
            <dt className="text-muted">Members</dt><dd>{members.data?.length ?? "…"} <Link className="ml-2 text-brand hover:underline" to="/team">Manage team</Link></dd>
            <dt className="text-muted">Workspaces</dt><dd>{clients.data?.length ?? "…"} <Link className="ml-2 text-brand hover:underline" to="/clients">Open</Link></dd>
            <dt className="text-muted">Appearance</dt><dd><Link className="text-brand hover:underline" to="/appearance">Light, dark &amp; accent colour</Link></dd>
          </dl>
        </Card>
      </div>
    </>
  );
}

export function ProfilePage() {
  const { user, firm, firms, switchFirm } = useAuth();
  return (
    <>
      <PageHeader title="Your profile" />
      <div className="grid gap-4 lg:grid-cols-2">
        <Card className="p-4 text-sm">
          <dl className="grid grid-cols-[120px_1fr] gap-y-2">
            <dt className="text-muted">Name</dt><dd>{user?.full_name}</dd>
            <dt className="text-muted">Email</dt><dd>{user?.email}</dd>
            <dt className="text-muted">Active firm</dt><dd>{firm?.name}</dd>
            <dt className="text-muted">Role</dt><dd>{firm?.role.replace("_", " ")}</dd>
          </dl>
        </Card>
        <Card>
          <CardHeader title="Your firms" sub="Data never crosses firms; switching reloads everything for the selected firm." />
          <ul className="divide-y divide-line">
            {firms.map((f) => (
              <li key={f.id} className="flex items-center justify-between px-4 py-2 text-sm">
                <span>{f.name} <span className="text-muted">· {f.role.replace("_", " ")}</span></span>
                {f.id === firm?.id ? <Badge tone="good">active</Badge> : <Button size="sm" variant="secondary" onClick={() => switchFirm(f.id)}>Switch</Button>}
              </li>
            ))}
          </ul>
        </Card>
      </div>
    </>
  );
}
