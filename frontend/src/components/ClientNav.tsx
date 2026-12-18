import { NavLink } from "react-router-dom";
import { isAdmin, isStaff, useAuth } from "../lib/auth";
import { cn } from "./ui";

export function ClientNav({ clientId }: { clientId: string }) {
  const { firm } = useAuth();
  const items = [
    { to: `/clients/${clientId}`, label: "Overview", end: true },
    { to: `/clients/${clientId}/documents`, label: "Documents" },
    ...(isStaff(firm?.role) ? [{ to: `/clients/${clientId}/upload`, label: "Upload" }] : []),
    { to: `/clients/${clientId}/processing`, label: "Processing" },
    { to: `/clients/${clientId}/chat`, label: "Ask" },
    ...(isAdmin(firm?.role) ? [{ to: `/clients/${clientId}/members`, label: "Members" }] : []),
  ];
  return (
    <div className="mb-5 flex gap-1 border-b border-line">
      {items.map((i) => (
        <NavLink key={i.to} to={i.to} end={i.end}
          className={({ isActive }) => cn("-mb-px border-b-2 px-3 py-2 text-sm", isActive ? "border-brand font-medium" : "border-transparent text-muted hover:text-ink")}>
          {i.label}
        </NavLink>
      ))}
    </div>
  );
}
