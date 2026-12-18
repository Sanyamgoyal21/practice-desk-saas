import { useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "../api/client";
import type { Session } from "../api/types";
import { Quote, ScanText, ShieldCheck } from "lucide-react";
import { Logo } from "../components/Layout";
import { Button, ErrorNote, Input, Label } from "../components/ui";
import { useAuth } from "../lib/auth";

const POINTS = [
  { icon: <ScanText className="h-5 w-5" />, title: "Reads every page", body: "Text PDFs, scans, photos and handwriting, with OCR where needed." },
  { icon: <Quote className="h-5 w-5" />, title: "Answers with citations", body: "Every answer points to the exact page, or says it was not found." },
  { icon: <ShieldCheck className="h-5 w-5" />, title: "Separate by design", body: "Each firm and client workspace is isolated on the server." },
];

function Shell({ title, sub, children, foot }: { title: string; sub: string; children: ReactNode; foot: ReactNode }) {
  return (
    <div className="grid min-h-full lg:grid-cols-[1.05fr_1fr]">
      <aside className="relative hidden overflow-hidden bg-brand p-12 text-on-brand lg:flex lg:flex-col">
        <div className="pointer-events-none absolute -right-24 -top-24 h-80 w-80 rounded-full bg-white/10" aria-hidden="true" />
        <div className="pointer-events-none absolute -bottom-32 -left-16 h-96 w-96 rounded-full bg-white/5" aria-hidden="true" />
        <Link to="/welcome" className="relative flex items-center gap-2.5">
          <Logo size="lg" />
          <span className="text-xl font-bold">Practice Desk</span>
        </Link>
        <div className="relative mt-auto max-w-md">
          <h2 className="text-[34px] font-bold leading-tight tracking-tight">Document intelligence for accounting firms.</h2>
          <ul className="mt-8 space-y-5">
            {POINTS.map((p) => (
              <li key={p.title} className="flex gap-3.5">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-white/15">{p.icon}</span>
                <span><span className="block font-semibold">{p.title}</span><span className="text-sm opacity-80">{p.body}</span></span>
              </li>
            ))}
          </ul>
        </div>
        <p className="relative mt-auto pt-10 text-xs opacity-70">Uploaded content is treated as data. Secrets stay on the server.</p>
      </aside>
      <main className="grid place-items-center px-5 py-10">
        <div className="w-full max-w-[400px]">
          <Link to="/welcome" className="mb-8 flex items-center gap-2.5 lg:hidden"><Logo size="lg" /><span className="text-xl font-bold">Practice Desk</span></Link>
          <h1 className="text-[28px] font-bold tracking-tight">{title}</h1>
          <p className="mb-7 mt-1.5 text-[15px] text-muted">{sub}</p>
          {children}
          <p className="mt-6 text-center text-sm text-muted">{foot}</p>
          <p className="mt-6 rounded-xl bg-stone-100 px-3.5 py-2.5 text-center text-xs leading-relaxed text-muted">
            Practice Desk is a demo built for the UBI SDE take-home. It is not an official UBI service — do not enter real UBI or banking credentials.
          </p>
        </div>
      </main>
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
    <Shell title="Sign in" sub="Document intelligence for your practice." foot={<>New firm? <Link className="font-semibold text-brand hover:underline" to="/register">Create an account</Link></>}>
      <form onSubmit={submit} className="space-y-4">
        <div><Label>Email</Label><Input type="email" autoComplete="email" required value={email} onChange={(e) => setEmail(e.target.value)} /></div>
        <div><Label>Password</Label><Input type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} /></div>
        <ErrorNote error={error} />
        <Button type="submit" className="h-11 w-full text-[15px]" loading={busy}>Sign in</Button>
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
      foot={<>Already have an account? <Link className="font-semibold text-brand hover:underline" to="/login">Sign in</Link></>}
    >
      <form onSubmit={submit} className="space-y-4">
        <div><Label>Full name</Label><Input required value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></div>
        <div><Label>Email</Label><Input type="email" required value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></div>
        <div><Label hint="(at least 8 characters)">Password</Label><Input type="password" minLength={8} required autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /></div>
        {!invite && <div><Label hint="(you can change it later)">Firm name</Label><Input value={f.firm_name} placeholder="e.g. Alder & Co" onChange={(e) => setF({ ...f, firm_name: e.target.value })} /></div>}
        <ErrorNote error={error} />
        <Button type="submit" className="h-11 w-full text-[15px]" loading={busy}>{invite ? "Join firm" : "Create account"}</Button>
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
    <Shell title="Set up your firm" sub="Name your firm and, optionally, create your first client workspace." foot={<Link className="font-semibold text-brand hover:underline" to="/">Skip for now</Link>}>
      <form onSubmit={submit} className="space-y-4">
        <div><Label>Firm name</Label><Input required value={firmName} onChange={(e) => setFirmName(e.target.value)} /></div>
        <div><Label hint="(optional)">First client workspace</Label><Input value={clientName} placeholder="e.g. Juniper Transit" onChange={(e) => setClientName(e.target.value)} /></div>
        <p className="text-xs text-muted">Each client workspace keeps its documents, search index and chat separate. You can invite colleagues and client users from Firm settings.</p>
        <ErrorNote error={error} />
        <Button type="submit" className="h-11 w-full text-[15px]" loading={busy}>Continue</Button>
      </form>
    </Shell>
  );
}
