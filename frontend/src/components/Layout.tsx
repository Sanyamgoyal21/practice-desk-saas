import { useQuery } from "@tanstack/react-query";
import {
  BarChart3, Bell, Briefcase, ChevronDown, Crown, FileText, HelpCircle, Home, Layers, LogOut, Menu, Moon, Palette,
  RefreshCw, Settings, ShieldCheck, Sparkles, Sun, UserRound, Users, X,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Activity, FirmStats, Role } from "../api/types";
import { ACTION_LABEL, activityIcon, activitySubject, actorLabel, fmtShort, TONE_CLS, usePopover } from "../lib/activity";
import { isAdmin, isStaff, useAuth } from "../lib/auth";
import { useTheme } from "../lib/theme";
import { cn } from "./ui";
import ubiLogo from "../assets/ubi-logo.png";

/** The UBI logo on a white chip, so it stays legible on light, dark and brand-coloured backgrounds. */
export function Logo({ size = "md" }: { size?: "md" | "lg" }) {
  return (
    <span className={cn("inline-flex shrink-0 items-center rounded-lg bg-white px-1.5 shadow-sm ring-1 ring-black/5", size === "lg" ? "h-10" : "h-8")}>
      <img src={ubiLogo} alt="UBI" className={size === "lg" ? "h-7 w-auto" : "h-6 w-auto"} draggable={false} />
    </span>
  );
}

const ROLE_META: Record<Role, { label: string; icon: ReactNode }> = {
  owner: { label: "Owner", icon: <Crown className="h-3.5 w-3.5 text-amber-500" /> },
  admin: { label: "Admin", icon: <ShieldCheck className="h-3.5 w-3.5 text-brand" /> },
  accountant: { label: "Accountant", icon: <Briefcase className="h-3.5 w-3.5 text-brand" /> },
  client_user: { label: "Client user", icon: <UserRound className="h-3.5 w-3.5 text-brand" /> },
};

const navCls = ({ isActive }: { isActive: boolean }) =>
  cn("group relative flex items-center gap-3 rounded-xl px-3 py-2.5 text-[15px] transition-colors",
    isActive ? "bg-brand-soft font-semibold text-brand" : "text-ink/80 hover:bg-stone-100 hover:text-ink");

function Sidebar({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { firm, firms, logout, switchFirm } = useAuth();
  const nav = useNavigate();
  const stats = useQuery({ queryKey: ["stats"], queryFn: () => api<FirmStats>("/firms/stats"), refetchInterval: 5000 });
  const active = stats.data ? stats.data.by_status.QUEUED + stats.data.by_status.PROCESSING : 0;
  const failed = stats.data?.by_status.FAILED ?? 0;
  const role = firm?.role ?? "client_user";
  const items: { to: string; label: string; icon: ReactNode; end?: boolean; badge?: ReactNode; show?: boolean }[] = [
    { to: "/", label: "Dashboard", icon: <Home className="h-5 w-5" />, end: true },
    { to: "/clients", label: "Client Workspaces", icon: <Layers className="h-5 w-5" /> },
    { to: "/documents", label: "Documents", icon: <FileText className="h-5 w-5" /> },
    { to: "/assistant", label: "AI Assistant", icon: <Sparkles className="h-5 w-5" /> },
    {
      to: "/jobs", label: "Processing Jobs", icon: <RefreshCw className={cn("h-5 w-5", active > 0 && "animate-spin [animation-duration:2.5s]")} />,
      badge: active > 0 ? <span className="rounded-full bg-info-soft px-1.5 text-[11px] font-semibold text-info">{active}</span>
        : failed > 0 ? <span className="rounded-full bg-bad-soft px-1.5 text-[11px] font-semibold text-bad">{failed}</span> : null,
    },
    { to: "/team", label: "Team & Access", icon: <Users className="h-5 w-5" />, show: isStaff(role) },
    { to: "/reports", label: "Reports", icon: <BarChart3 className="h-5 w-5" /> },
  ];
  return (
    <>
      <div className={cn("fixed inset-0 z-30 bg-black/40 backdrop-blur-[2px] transition-opacity lg:hidden", open ? "opacity-100" : "pointer-events-none opacity-0")} onClick={onClose} />
      <aside className={cn("fixed inset-y-0 left-0 z-40 flex w-[272px] shrink-0 flex-col border-r border-line bg-surface transition-transform lg:static lg:translate-x-0",
        open ? "translate-x-0" : "-translate-x-full")}>
        <div className="sidebar-wave pointer-events-none absolute inset-x-0 bottom-28 h-40" aria-hidden="true" />
        <div className="relative flex items-center justify-between px-5 pb-5 pt-5">
          <Link to="/" className="flex items-center gap-2.5"><Logo size="lg" /><span className="text-xl font-bold tracking-tight">Practice Desk</span></Link>
          <button className="rounded-lg p-1.5 text-muted hover:bg-stone-100 lg:hidden" onClick={onClose} aria-label="Close menu"><X className="h-5 w-5" /></button>
        </div>
        <div className="relative px-4">
          <div className="mb-1.5 px-1 text-[11px] font-semibold uppercase tracking-wider text-muted">Firm</div>
          <div className="relative">
            <select aria-label="Switch firm" disabled={firms.length < 2} value={firm?.id}
              onChange={async (e) => { await switchFirm(e.target.value); nav("/"); }}
              className="h-11 w-full appearance-none truncate rounded-xl border border-line bg-surface pl-10 pr-9 text-sm font-medium shadow-sm focus:border-brand focus:outline-none disabled:opacity-100">
              {firms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </select>
            <Layers className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />
            {firms.length > 1 && <ChevronDown className="pointer-events-none absolute right-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" />}
          </div>
          <span className="mt-2 inline-flex items-center gap-1.5 rounded-full border border-line bg-surface px-3 py-1 text-xs font-medium">
            {ROLE_META[role].icon}Role: {ROLE_META[role].label}
          </span>
        </div>
        <nav className="relative mt-5 flex flex-col gap-1 px-3" aria-label="Main">
          {items.filter((i) => i.show !== false).map((i) => (
            <NavLink key={i.to} to={i.to} end={i.end} className={navCls}>
              {({ isActive }) => (<>
                {isActive && <span className="absolute inset-y-2 left-0 w-1 rounded-r-full bg-brand" />}
                {i.icon}<span className="flex-1">{i.label}</span>{i.badge}
              </>)}
            </NavLink>
          ))}
        </nav>
        <div className="relative mt-auto flex flex-col gap-1 border-t border-line px-3 py-3">
          {isAdmin(role) && <NavLink to="/settings" className={navCls}><Settings className="h-5 w-5" />Firm Settings</NavLink>}
          <NavLink to="/help" className={navCls}><HelpCircle className="h-5 w-5" />Help &amp; Support</NavLink>
          <button onClick={async () => { await logout(); nav("/login"); }} className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-[15px] font-semibold text-brand hover:bg-brand-soft">
            <LogOut className="h-5 w-5" />Sign Out
          </button>
        </div>
      </aside>
    </>
  );
}

function seenKey(userId?: string, firmId?: string) { return `pd.seen.${userId}.${firmId}`; }

function Notifications() {
  const { user, firm } = useAuth();
  const nav = useNavigate();
  const [open, setOpen, ref] = usePopover<HTMLDivElement>();
  const feed = useQuery({ queryKey: ["activity", 12], queryFn: () => api<Activity[]>("/firms/activity?limit=12"), refetchInterval: 15000 });
  const key = seenKey(user?.id, firm?.id);
  const [seen, setSeen] = useState(() => Number(localStorage.getItem(key) || 0));
  useEffect(() => setSeen(Number(localStorage.getItem(key) || 0)), [key]);
  const items = feed.data ?? [];
  const newest = items[0]?.id ?? 0;
  const unread = items.filter((a) => a.id > seen && a.user_id !== user?.id).length;
  const toggle = () => {
    setOpen(!open);
    if (!open && newest) { localStorage.setItem(key, String(newest)); setSeen(newest); }
  };
  return (
    <div className="relative" ref={ref}>
      <button onClick={toggle} aria-label={unread ? `Notifications, ${unread} new` : "Notifications"} aria-expanded={open}
        className="relative grid h-10 w-10 place-items-center rounded-full text-ink/80 hover:bg-stone-100">
        <Bell className="h-[22px] w-[22px]" />
        {unread > 0 && <span className="absolute right-2 top-1.5 h-2.5 w-2.5 rounded-full bg-[#34c759] ring-2 ring-surface" />}
      </button>
      {open && (
        <div className="menu-pop right-0 top-12 w-[340px] p-0">
          <div className="flex items-center justify-between border-b border-line px-4 py-3"><span className="font-semibold">Notifications</span>
            <button className="text-sm font-medium text-brand hover:underline" onClick={() => { setOpen(false); nav("/activity"); }}>View all</button></div>
          <ul className="max-h-[360px] overflow-auto py-1">
            {items.length === 0 && <li className="px-4 py-6 text-center text-sm text-muted">You're all caught up.</li>}
            {items.map((a) => {
              const m = activityIcon(a);
              return (
                <li key={a.id} className="flex gap-3 px-4 py-2.5 text-sm">
                  <span className={cn("grid h-8 w-8 shrink-0 place-items-center rounded-full", TONE_CLS[m.tone])}>{m.icon}</span>
                  <span className="min-w-0 flex-1">
                    <span className="text-muted">{actorLabel(a, user?.id)} {ACTION_LABEL[a.action] ?? a.action}</span>
                    {activitySubject(a) && <span className="block truncate font-medium">{activitySubject(a)}</span>}
                    <span className="text-xs text-muted">{fmtShort(a.created_at)}{a.client_name && ` · ${a.client_name}`}</span>
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      )}
    </div>
  );
}

function ProfileMenu() {
  const { user, firm, logout } = useAuth();
  const nav = useNavigate();
  const [open, setOpen, ref] = usePopover<HTMLDivElement>();
  const initial = (user?.full_name || "?").trim().charAt(0).toUpperCase();
  const go = (to: string) => { setOpen(false); nav(to); };
  return (
    <div className="relative" ref={ref}>
      <button onClick={() => setOpen(!open)} aria-expanded={open} aria-haspopup="menu" className="flex items-center gap-2.5 rounded-full py-1 pl-1 pr-2 hover:bg-stone-100">
        <span className="grid h-10 w-10 place-items-center rounded-full bg-brand text-lg font-semibold text-on-brand">{initial}</span>
        <span className="hidden max-w-[140px] truncate font-semibold sm:block">{user?.full_name.split(" ")[0]}</span>
        <ChevronDown className="h-4 w-4 text-muted" />
      </button>
      {open && (
        <div className="menu-pop right-0 top-14 w-60" role="menu">
          <div className="px-2.5 pb-2 pt-1.5"><div className="truncate font-semibold">{user?.full_name}</div><div className="truncate text-xs text-muted">{user?.email}</div>
            <div className="mt-0.5 text-xs text-muted">{firm?.name}</div></div>
          <div className="my-1 border-t border-line" />
          <button role="menuitem" className="menu-item" onClick={() => go("/profile")}><UserRound className="h-4 w-4" />Your profile</button>
          <button role="menuitem" className="menu-item" onClick={() => go("/appearance")}><Palette className="h-4 w-4" />Appearance</button>
          <button role="menuitem" className="menu-item" onClick={() => go("/help")}><HelpCircle className="h-4 w-4" />Help &amp; Support</button>
          <div className="my-1 border-t border-line" />
          <button role="menuitem" className="menu-item text-bad" onClick={async () => { await logout(); nav("/login"); }}><LogOut className="h-4 w-4" />Sign out</button>
        </div>
      )}
    </div>
  );
}

function ThemeQuickToggle() {
  const { dark, set } = useTheme();
  return (
    <button onClick={() => set({ appearance: dark ? "light" : "dark", automatic: false })} aria-label={dark ? "Switch to light appearance" : "Switch to dark appearance"}
      title={dark ? "Light appearance" : "Dark appearance"} className="grid h-10 w-10 place-items-center rounded-full text-ink/80 hover:bg-stone-100">
      {dark ? <Sun className="h-[21px] w-[21px]" /> : <Moon className="h-[21px] w-[21px]" />}
    </button>
  );
}

export function Layout() {
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  useEffect(() => setOpen(false), [loc.pathname]);
  return (
    <div className="flex h-full">
      <Sidebar open={open} onClose={() => setOpen(false)} />
      <div className="relative flex min-w-0 flex-1 flex-col overflow-hidden">
        <div className="app-wave pointer-events-none absolute inset-x-0 top-0 h-48" aria-hidden="true" />
        <header className="relative flex items-center justify-between gap-2 px-4 py-3 sm:px-6 lg:px-8">
          <button className="grid h-10 w-10 place-items-center rounded-xl text-ink/80 hover:bg-stone-100 lg:hidden" onClick={() => setOpen(true)} aria-label="Open menu"><Menu className="h-5 w-5" /></button>
          <div className="ml-auto flex items-center gap-1 sm:gap-2"><ThemeQuickToggle /><Notifications /><ProfileMenu /></div>
        </header>
        <main className="relative min-w-0 flex-1 overflow-y-auto">
          <div className="mx-auto max-w-[1400px] px-4 pb-12 sm:px-6 lg:px-8"><Outlet /></div>
        </main>
      </div>
    </div>
  );
}
