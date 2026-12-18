import { useQuery } from "@tanstack/react-query";
import { Building2, FolderOpen, LayoutDashboard, LogOut, Settings, UserRound } from "lucide-react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { api } from "../api/client";
import type { Client } from "../api/types";
import { isAdmin, useAuth } from "../lib/auth";
import { cn, Select } from "./ui";

const linkCls = ({ isActive }: { isActive: boolean }) =>
  cn("flex items-center gap-2 rounded-md px-2.5 py-1.5 text-sm", isActive ? "bg-brand-soft font-medium text-brand" : "text-ink hover:bg-stone-100");

export function Layout() {
  const { user, firm, firms, logout, switchFirm } = useAuth();
  const nav = useNavigate();
  const clients = useQuery({ queryKey: ["clients"], queryFn: () => api<Client[]>("/clients") });
  return (
    <div className="flex h-full">
      <aside className="flex w-60 shrink-0 flex-col border-r border-line bg-white">
        <div className="flex items-center gap-2 px-4 py-4">
          <div className="grid h-7 w-7 place-items-center rounded-md bg-brand text-sm font-bold text-white">P</div>
          <span className="font-semibold">Practice Desk</span>
        </div>
        <div className="px-3">
          <label className="mb-1 block text-[11px] uppercase tracking-wide text-muted">Firm</label>
          {firms.length > 1 ? (
            <Select aria-label="Switch firm" className="w-full" value={firm?.id} onChange={async (e) => { await switchFirm(e.target.value); nav("/"); }}>
              {firms.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </Select>
          ) : (
            <div className="flex items-center gap-2 rounded-md border border-line px-2 py-1.5 text-sm"><Building2 className="h-4 w-4 text-muted" />{firm?.name}</div>
          )}
          <p className="mt-1 text-xs text-muted">Role: {firm?.role.replace("_", " ")}</p>
        </div>
        <nav className="mt-4 flex flex-col gap-0.5 px-2">
          <NavLink to="/" end className={linkCls}><LayoutDashboard className="h-4 w-4" />Dashboard</NavLink>
          <NavLink to="/clients" end className={linkCls}><FolderOpen className="h-4 w-4" />Client workspaces</NavLink>
        </nav>
        <div className="mt-4 px-4 text-[11px] uppercase tracking-wide text-muted">Your clients</div>
        <div className="mt-1 flex-1 overflow-y-auto px-2">
          {(clients.data ?? []).map((c) => (
            <NavLink key={c.id} to={`/clients/${c.id}`} className={({ isActive }) => cn(linkCls({ isActive }), "truncate")}>
              <span className="truncate">{c.name}</span>
            </NavLink>
          ))}
          {clients.data?.length === 0 && <p className="px-2.5 py-1 text-xs text-muted">No workspaces assigned to you yet.</p>}
        </div>
        <div className="border-t border-line p-2">
          {isAdmin(firm?.role) && <NavLink to="/settings" className={linkCls}><Settings className="h-4 w-4" />Firm settings</NavLink>}
          <NavLink to="/profile" className={linkCls}><UserRound className="h-4 w-4" /><span className="truncate">{user?.full_name}</span></NavLink>
          <button onClick={async () => { await logout(); nav("/login"); }} className="flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-sm text-muted hover:bg-stone-100">
            <LogOut className="h-4 w-4" />Sign out
          </button>
        </div>
      </aside>
      <main className="min-w-0 flex-1 overflow-y-auto">
        <div className="mx-auto max-w-6xl px-6 py-6"><Outlet /></div>
      </main>
    </div>
  );
}
