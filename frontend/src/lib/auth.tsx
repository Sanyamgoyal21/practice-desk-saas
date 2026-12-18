import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api, onAuthLost, refreshSession, setAccessToken } from "../api/client";
import type { FirmSummary, Session, User } from "../api/types";

interface AuthState {
  ready: boolean;
  user: User | null;
  firm: FirmSummary | null;
  firms: FirmSummary[];
  apply: (s: Session) => void;
  logout: () => Promise<void>;
  switchFirm: (firmId: string) => Promise<void>;
}
const Ctx = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient();
  const [ready, setReady] = useState(false);
  const [user, setUser] = useState<User | null>(null);
  const [firm, setFirm] = useState<FirmSummary | null>(null);
  const [firms, setFirms] = useState<FirmSummary[]>([]);

  const apply = useCallback((s: Session) => {
    setAccessToken(s.access_token);
    setUser(s.user);
    setFirm(s.active_firm);
    setFirms(s.firms);
  }, []);
  const clear = useCallback(() => {
    setAccessToken(null);
    setUser(null);
    setFirm(null);
    setFirms([]);
    qc.clear();
  }, [qc]);

  useEffect(() => {
    refreshSession().then((s) => s && apply(s)).finally(() => setReady(true));
    return onAuthLost(clear);
  }, [apply, clear]);

  const logout = async () => {
    try {
      await api("/auth/logout", { method: "POST" });
    } finally {
      clear();
    }
  };
  const switchFirm = async (firmId: string) => {
    const s = await api<Session>("/auth/switch-firm", { body: { firm_id: firmId } });
    qc.clear(); // nothing from the previous firm stays in the cache
    apply(s);
  };
  return <Ctx.Provider value={{ ready, user, firm, firms, apply, logout, switchFirm }}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth outside provider");
  return c;
}
export const isAdmin = (r?: string | null) => r === "owner" || r === "admin";
export const isStaff = (r?: string | null) => r === "owner" || r === "admin" || r === "accountant";
