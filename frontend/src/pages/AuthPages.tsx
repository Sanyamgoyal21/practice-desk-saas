import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { Session } from "../api/types";
import { Button, Card, ErrorNote, Input, Label } from "../components/ui";
import { useAuth } from "../lib/auth";

function Shell({ title, sub, children, foot }: { title: string; sub: string; children: ReactNode; foot: ReactNode }) {
  return (
    <div className="grid min-h-full place-items-center px-4 py-10">
      <div className="w-full max-w-sm">
        <div className="mb-6 flex items-center gap-2">
          <div className="grid h-8 w-8 place-items-center rounded-md bg-brand font-bold text-on-brand">P</div>
          <span className="text-lg font-semibold">Practice Desk</span>
        </div>
        <Card className="p-6">
          <h1 className="text-lg font-semibold">{title}</h1>
          <p className="mb-5 mt-1 text-sm text-muted">{sub}</p>
          {children}
        </Card>
        <p className="mt-4 text-center text-sm text-muted">{foot}</p>
      </div>
    </div>
  );
}

export function LoginPage() {
  const { apply } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const s = await api<Session>("/auth/login", { body: { email, password } });
      apply(s);
      nav(s.active_firm ? "/" : "/onboarding");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Shell title="Sign in" sub="Document intelligence for your practice." foot={<>New firm? <Link className="text-brand underline" to="/register">Create an account</Link></>}>
      <form onSubmit={submit} className="space-y-3">
        <div><Label>Email</Label><Input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
        <div><Label>Password</Label><Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
        <ErrorNote error={error} />
        <Button type="submit" className="w-full" loading={busy}>Sign in</Button>
      </form>
    </Shell>
  );
}

export function RegisterPage() {
  const { apply } = useAuth();
  const nav = useNavigate();
  const [params] = useSearchParams();
  const invite = params.get("invite");
  const [f, setF] = useState({ email: params.get("email") ?? "", password: "", full_name: "", firm_name: "" });
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const body = invite ? { email: f.email, password: f.password, full_name: f.full_name, invite_token: invite } : { ...f, firm_name: f.firm_name || undefined };
      const s = await api<Session>("/auth/register", { body });
      apply(s);
      nav(invite ? "/" : "/onboarding");
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Shell
      title={invite ? "Accept your invitation" : "Create your firm"}
      sub={invite ? "You were invited to join a firm. Use the email address the invitation was sent to." : "Signing up creates a new, separate firm with you as its owner."}
      foot={<>Already have an account? <Link className="text-brand underline" to="/login">Sign in</Link></>}
    >
      <form onSubmit={submit} className="space-y-3">
        <div><Label>Full name</Label><Input required value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></div>
        <div><Label>Email</Label><Input type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></div>
        <div><Label hint="(at least 8 characters)">Password</Label><Input type="password" minLength={8} required autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></div>
        {!invite && <div><Label hint="(you can change it later)">Firm name</Label><Input value={f.firm_name} placeholder="e.g. Alder & Co" onChange={(e) => setF({ ...f, firm_name: e.target.value })} /></div>}
        <ErrorNote error={error} />
        <Button type="submit" className="w-full" loading={busy}>{invite ? "Join firm" : "Create account"}</Button>
      </form>
    </Shell>
  );
}

export function OnboardingPage() {
  const { firm, apply } = useAuth();
  const qc = useQueryClient();
  const nav = useNavigate();
  const [firmName, setFirmName] = useState(firm?.name ?? "");
  const [clientName, setClientName] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      if (!firm) {
        const created = await api<{ id: string }>("/firms", { body: { name: firmName } });
        apply(await api<Session>("/auth/switch-firm", { body: { firm_id: created.id } }));
      } else if (firmName && firmName !== firm.name) {
        await api("/firms/current", { method: "PATCH", body: { name: firmName } });
        apply(await api<Session>("/auth/switch-firm", { body: { firm_id: firm.id } }));
      }
      let to = "/";
      if (clientName.trim()) {
        const c = await api<{ id: string }>("/clients", { body: { name: clientName.trim() } });
        to = `/clients/${c.id}/upload`;
      }
      qc.invalidateQueries();
      nav(to);
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Shell title="Set up your firm" sub="Name your firm and, optionally, create your first client workspace." foot={<Link className="text-brand underline" to="/">Skip for now</Link>}>
      <form onSubmit={submit} className="space-y-3">
        <div><Label>Firm name</Label><Input required value={firmName} onChange={(e) => setFirmName(e.target.value)} /></div>
        <div><Label hint="(optional)">First client workspace</Label><Input value={clientName} placeholder="e.g. Juniper Transit" onChange={(e) => setClientName(e.target.value)} /></div>
        <p className="text-xs text-muted">Each client workspace keeps its documents, search index and chat separate. You can invite colleagues and client users from Firm settings.</p>
        <ErrorNote error={error} />
        <Button type="submit" className="w-full" loading={busy}>Continue</Button>
      </form>
    </Shell>
  );
}
