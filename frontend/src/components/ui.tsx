import clsx from "clsx";
import { CheckCircle2, Clock, Loader2, XCircle } from "lucide-react";
import type { ButtonHTMLAttributes, InputHTMLAttributes, ReactNode, SelectHTMLAttributes, TextareaHTMLAttributes } from "react";
import type { DocStatus } from "../api/types";

export const cn = clsx;

type Variant = "primary" | "secondary" | "ghost" | "danger";
export function Button({ variant = "primary", size = "md", loading, className, children, ...p }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: "sm" | "md"; loading?: boolean }) {
  return (
    <button
      {...p}
      disabled={p.disabled || loading}
      className={cn(
        "inline-flex items-center justify-center gap-1.5 rounded-xl font-semibold transition-all active:scale-[.98] disabled:opacity-50 disabled:cursor-not-allowed disabled:active:scale-100",
        size === "sm" ? "h-8 rounded-[10px] px-3 text-[13px]" : "h-10 px-4 text-sm",
        variant === "primary" && "bg-brand text-on-brand shadow-[0_6px_16px_-8px_var(--color-brand)] hover:brightness-110",
        variant === "secondary" && "border border-line bg-surface shadow-[0_1px_2px_rgba(0,0,0,.04)] hover:bg-stone-50",
        variant === "ghost" && "hover:bg-stone-100 text-ink",
        variant === "danger" && "bg-bad text-white hover:brightness-110",
        className,
      )}
    >
      {loading && <Loader2 className="h-4 w-4 animate-spin" />}
      {children}
    </button>
  );
}

export function Input({ className, ...p }: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...p} className={cn("h-10 w-full rounded-xl border border-line bg-surface px-3.5 text-sm placeholder:text-stone-400 transition-shadow focus:border-brand focus:outline-none focus:ring-4 focus:ring-brand/15", className)} />;
}
export function Textarea({ className, ...p }: TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea {...p} className={cn("w-full rounded-xl border border-line bg-surface px-3.5 py-2.5 text-sm placeholder:text-stone-400 transition-shadow focus:border-brand focus:outline-none focus:ring-4 focus:ring-brand/15", className)} />;
}
export function Select({ className, children, ...p }: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...p} className={cn("h-10 rounded-xl border border-line bg-surface px-3 text-sm focus:border-brand focus:outline-none focus:ring-4 focus:ring-brand/15", className)}>{children}</select>;
}
export function Label({ children, hint }: { children: ReactNode; hint?: ReactNode }) {
  return (
    <label className="mb-1.5 block text-sm font-semibold">
      {children} {hint && <span className="font-normal text-muted">{hint}</span>}
    </label>
  );
}
export function Card({ className, children }: { className?: string; children: ReactNode }) {
  return <div className={cn("rounded-2xl border border-line bg-surface shadow-[0_1px_2px_rgba(0,0,0,.04)]", className)}>{children}</div>;
}
export function CardHeader({ title, action, sub }: { title: ReactNode; action?: ReactNode; sub?: ReactNode }) {
  return (
    <div className="flex items-start justify-between gap-3 border-b border-line px-5 py-4">
      <div>
        <h2 className="text-base font-bold">{title}</h2>
        {sub && <p className="mt-0.5 text-xs text-muted">{sub}</p>}
      </div>
      {action}
    </div>
  );
}
export function Badge({ tone = "neutral", children, title }: { tone?: "neutral" | "good" | "warn" | "bad" | "info"; children: ReactNode; title?: string }) {
  return (
    <span title={title} className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize",
      tone === "neutral" && "bg-stone-100 text-stone-700",
      tone === "good" && "bg-brand-soft text-brand",
      tone === "warn" && "bg-warn-soft text-warn",
      tone === "bad" && "bg-bad-soft text-bad",
      tone === "info" && "bg-info-soft text-info")}>{children}</span>
  );
}
export function StatusBadge({ status }: { status: DocStatus | string }) {
  const m: Record<string, { cls: string; icon: ReactNode }> = {
    READY: { cls: "bg-brand-soft text-brand", icon: <CheckCircle2 className="h-3.5 w-3.5" /> },
    FAILED: { cls: "bg-bad-soft text-bad", icon: <XCircle className="h-3.5 w-3.5" /> },
    PROCESSING: { cls: "bg-info-soft text-info", icon: <Loader2 className="h-3.5 w-3.5 animate-spin" /> },
    QUEUED: { cls: "bg-warn-soft text-warn", icon: <Clock className="h-3.5 w-3.5" /> },
  };
  const x = m[status] ?? m.QUEUED;
  return <span className={cn("inline-flex items-center gap-1 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-bold tracking-wide", x.cls)}>{x.icon}{status}</span>;
}
export function PageHeader({ title, sub, actions, crumbs }: { title: ReactNode; sub?: ReactNode; actions?: ReactNode; crumbs?: ReactNode }) {
  return (
    <div className="mb-6">
      {crumbs && <div className="mb-1.5 text-[13px] font-medium text-muted [&_a]:text-brand">{crumbs}</div>}
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0">
          <h1 className="truncate text-[26px] font-bold tracking-tight sm:text-[30px]">{title}</h1>
          {sub && <p className="mt-1 text-[15px] text-muted">{sub}</p>}
        </div>
        {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
      </div>
    </div>
  );
}
export function Empty({ icon, title, children }: { icon?: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center px-6 py-10 text-center">
      {icon && <div className="mb-3 grid h-14 w-14 place-items-center rounded-2xl bg-brand-soft text-brand [&_svg]:h-6 [&_svg]:w-6">{icon}</div>}
      <p className="font-semibold">{title}</p>
      {children && <div className="mt-1 max-w-md text-sm text-muted">{children}</div>}
    </div>
  );
}
export function Spinner({ label = "Loading" }: { label?: string }) {
  return <div className="flex items-center gap-2 p-6 text-sm text-muted"><Loader2 className="h-4 w-4 animate-spin" />{label}…</div>;
}
export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  const msg = error instanceof Error ? error.message : String(error);
  return <div role="alert" className="rounded-xl border border-bad/30 bg-bad-soft px-3.5 py-2.5 text-sm text-bad">{msg}</div>;
}
export function Tabs<T extends string>({ value, onChange, items }: { value: T; onChange: (v: T) => void; items: { value: T; label: ReactNode }[] }) {
  return (
    <div role="tablist" className="inline-flex max-w-full gap-0.5 overflow-x-auto rounded-[12px] bg-stone-100 p-[3px]">
      {items.map((i) => (
        <button key={i.value} role="tab" aria-selected={value === i.value} onClick={() => onChange(i.value)}
          className={cn("whitespace-nowrap rounded-[9px] px-3.5 py-1.5 text-[13px] font-medium transition-all",
            value === i.value ? "bg-surface text-ink shadow-[0_1px_3px_rgba(0,0,0,.15)]" : "text-muted hover:text-ink")}>
          {i.label}
        </button>
      ))}
    </div>
  );
}
export function Table({ head, children, className }: { head: ReactNode[]; children: ReactNode; className?: string }) {
  return (
    <div className={cn("overflow-x-auto p-2", className)}>
      <table className="w-full text-sm">
        <thead><tr className="bg-stone-50 text-left text-[13px] font-semibold text-ink/80">{head.map((h, i) => <th key={i} className="px-3 py-2.5 first:rounded-l-xl first:pl-4 last:rounded-r-xl">{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-line [&>tr:hover]:bg-stone-50/70 [&>tr>td:first-child]:pl-4">{children}</tbody>
      </table>
    </div>
  );
}
export const fmtDate = (s?: string | null) => (s ? new Date(s).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—");
export const fmtBytes = (n: number) => (n > 1e6 ? `${(n / 1e6).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1e3))} KB`);
export const fmtNum = (n: number | null | undefined) => (n === null || n === undefined ? "—" : n.toLocaleString(undefined, { maximumFractionDigits: 2 }));
