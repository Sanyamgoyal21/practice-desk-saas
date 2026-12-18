import { AlertTriangle, FileText, FolderPlus, MessageSquare, RotateCw, Trash2, Upload, UserCog, UserPlus, Users } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import type { Activity } from "../api/types";

export const ACTION_LABEL: Record<string, string> = {
  "document.uploaded": "uploaded", "document.duplicate_upload": "re-uploaded (duplicate)", "document.retried": "retried processing of",
  "document.deleted": "deleted", "chat.asked": "asked a question", "client.created": "created workspace", "client.member_added": "assigned a member",
  "client.member_removed": "removed a member", "member.invited": "invited", "member.role_changed": "changed a role", "document.exported": "exported",
  "client.exported": "exported workspace data", "user.registered": "joined", "firm.created": "created the firm",
};

export function activityIcon(a: Activity): { icon: ReactNode; tone: "good" | "warn" | "bad" | "info" | "neutral" } {
  const failed = typeof a.detail?.filename === "string" && /fail|corrupt/i.test(a.detail.filename);
  switch (a.action) {
    case "document.uploaded":
    case "document.duplicate_upload": return { icon: failed ? <AlertTriangle className="h-4 w-4" /> : <Upload className="h-4 w-4" />, tone: failed ? "warn" : "good" };
    case "document.retried": return { icon: <RotateCw className="h-4 w-4" />, tone: "info" };
    case "document.deleted": return { icon: <Trash2 className="h-4 w-4" />, tone: "bad" };
    case "chat.asked": return { icon: <MessageSquare className="h-4 w-4" />, tone: "info" };
    case "client.created": return { icon: <FolderPlus className="h-4 w-4" />, tone: "good" };
    case "member.invited":
    case "user.registered": return { icon: <UserPlus className="h-4 w-4" />, tone: "info" };
    case "member.role_changed": return { icon: <UserCog className="h-4 w-4" />, tone: "neutral" };
    case "client.member_added":
    case "client.member_removed": return { icon: <Users className="h-4 w-4" />, tone: "neutral" };
    default: return { icon: <FileText className="h-4 w-4" />, tone: "neutral" };
  }
}

export const TONE_CLS = {
  good: "bg-brand-soft text-brand",
  warn: "bg-warn-soft text-warn",
  bad: "bg-bad-soft text-bad",
  info: "bg-info-soft text-info",
  neutral: "bg-stone-100 text-stone-700",
} as const;

export function actorLabel(a: Activity, meId?: string) {
  if (a.user_id && a.user_id === meId) return "You";
  return a.actor_name || "Someone";
}
export function activitySubject(a: Activity): string | null {
  return a.detail?.filename ?? a.detail?.name ?? a.detail?.email ?? null;
}

export const fmtShort = (s: string) => {
  const d = new Date(s);
  const diff = (Date.now() - d.getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return d.toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
};

/** Closes a popover when the user clicks outside it or presses Escape. */
export function usePopover<T extends HTMLElement>(): [boolean, (v: boolean) => void, RefObject<T | null>] {
  const [open, setOpen] = useState(false);
  const ref = useRef<T>(null);
  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => { if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("mousedown", onDown);
    document.addEventListener("keydown", onKey);
    return () => { document.removeEventListener("mousedown", onDown); document.removeEventListener("keydown", onKey); };
  }, [open]);
  return [open, setOpen, ref];
}
