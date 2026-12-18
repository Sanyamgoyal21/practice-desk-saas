import { FileText, LayoutGrid, MessageSquare, RefreshCw, Upload, Users } from "lucide-react";
import { NavLink } from "react-router-dom";
import { isAdmin, isStaff, useAuth } from "../lib/auth";
import { cn } from "./ui";

export function ClientNav({ clientId }: { clientId: string }) {
  const { firm } = useAuth();
  const ic = "h-4 w-4";
  const items = [
    { to: `/clients/${clientId}`, label: "Overview", end: true, icon: <LayoutGrid className={ic} /> },
    { to: `/clients/${clientId}/documents`, label: "Documents", icon: <FileText className={ic} /> },
    ...(isStaff(firm?.role) ? [{ to: `/clients/${clientId}/upload`, label: "Upload", icon: <Upload className={ic} /> }] : []),
    { to: `/clients/${clientId}/processing`, label: "Processing", icon: <RefreshCw className={ic} /> },
    { to: `/clients/${clientId}/chat`, label: "Ask", icon: <MessageSquare className={ic} /> },
    ...(isAdmin(firm?.role) ? [{ to: `/clients/${clientId}/members`, label: "Members", icon: <Users className={ic} /> }] : []),
  ];
  return (
    <nav aria-label="Workspace" className="mb-6 inline-flex max-w-full gap-0.5 overflow-x-auto rounded-[14px] border border-line bg-surface p-1 shadow-[0_1px_2px_rgba(0,0,0,.04)]">
      {items.map((i) => (
        <NavLink key={i.to} to={i.to} end={i.end}
          className={({ isActive }) => cn("inline-flex items-center gap-2 whitespace-nowrap rounded-[10px] px-3.5 py-2 text-sm transition-colors",
            isActive ? "bg-brand-soft font-semibold text-brand" : "text-muted hover:bg-stone-100 hover:text-ink")}>
          {i.icon}{i.label}
        </NavLink>
      ))}
    </nav>
  );
}
