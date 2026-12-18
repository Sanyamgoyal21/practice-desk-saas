import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

// Personal display preferences, modelled on the iPhone's Display & Brightness screen.
// They live in this browser only (localStorage): nothing here is sent to the server.
export type Appearance = "light" | "dark";
export type TextSize = "small" | "default" | "large";
export interface ThemePrefs { appearance: Appearance; automatic: boolean; accent: AccentId; textSize: TextSize }

export const ACCENTS = [
  { id: "green", name: "Green", light: "#15803d", dark: "#34c759" },
  { id: "forest", name: "Forest", light: "#1f4f46", dark: "#5fbfa8" },
  { id: "blue", name: "Blue", light: "#0062cc", dark: "#0a84ff" },
  { id: "indigo", name: "Indigo", light: "#4f46e5", dark: "#7d7aff" },
  { id: "purple", name: "Purple", light: "#8e3fc4", dark: "#bf5af2" },
  { id: "pink", name: "Pink", light: "#c81e5b", dark: "#ff375f" },
  { id: "orange", name: "Orange", light: "#c2410c", dark: "#ff9f0a" },
  { id: "teal", name: "Teal", light: "#0f766e", dark: "#40c8e0" },
] as const;
export type AccentId = (typeof ACCENTS)[number]["id"];

const KEY = "pd.theme";
const DEFAULTS: ThemePrefs = { appearance: "light", automatic: false, accent: "green", textSize: "default" };
const SIZE_PX: Record<TextSize, string> = { small: "15px", default: "16px", large: "17.5px" };

export function loadPrefs(): ThemePrefs {
  try {
    const p = JSON.parse(localStorage.getItem(KEY) || "{}");
    return {
      appearance: p.appearance === "dark" ? "dark" : "light",
      automatic: !!p.automatic,
      accent: ACCENTS.some((a) => a.id === p.accent) ? p.accent : DEFAULTS.accent,
      textSize: p.textSize in SIZE_PX ? p.textSize : DEFAULTS.textSize,
    };
  } catch {
    return DEFAULTS;
  }
}

const systemDark = () => typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches;
export const resolveDark = (p: ThemePrefs) => (p.automatic ? systemDark() : p.appearance === "dark");

/** Applies the preferences to <html>; safe to call before React renders (avoids a light flash). */
export function applyPrefs(p: ThemePrefs) {
  const root = document.documentElement;
  const dark = resolveDark(p);
  const accent = ACCENTS.find((a) => a.id === p.accent) ?? ACCENTS[0];
  root.classList.toggle("dark", dark);
  root.style.colorScheme = dark ? "dark" : "light";
  root.style.setProperty("--color-brand", dark ? accent.dark : accent.light);
  root.style.setProperty("--color-on-brand", dark && ["green", "orange", "teal", "forest"].includes(accent.id) ? "#06140f" : "#ffffff");
  root.style.fontSize = SIZE_PX[p.textSize];
}

interface ThemeState { prefs: ThemePrefs; dark: boolean; set: (patch: Partial<ThemePrefs>) => void }
const Ctx = createContext<ThemeState | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [prefs, setPrefs] = useState<ThemePrefs>(loadPrefs);
  const [dark, setDark] = useState(() => resolveDark(prefs));

  useEffect(() => {
    applyPrefs(prefs);
    setDark(resolveDark(prefs));
    localStorage.setItem(KEY, JSON.stringify(prefs));
    if (!prefs.automatic || typeof matchMedia !== "function") return;
    // "Automatic" follows the operating system, like iOS switching at sunset.
    const mq = matchMedia("(prefers-color-scheme: dark)");
    const onChange = () => { applyPrefs(prefs); setDark(mq.matches); };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, [prefs]);

  const set = (patch: Partial<ThemePrefs>) => setPrefs((p) => ({ ...p, ...patch }));
  return <Ctx.Provider value={{ prefs, dark, set }}>{children}</Ctx.Provider>;
}

export function useTheme() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useTheme outside provider");
  return c;
}
