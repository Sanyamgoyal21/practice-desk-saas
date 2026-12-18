// API client. The access token lives only in memory; the refresh token is an httpOnly cookie the
// browser sends to /api/auth/refresh. Files (page images, originals) are fetched with the
// Authorization header and shown through object URLs, so no token ever appears in a URL.
let accessToken: string | null = null;
let refreshing: Promise<boolean> | null = null;
const listeners = new Set<() => void>();

export function setAccessToken(t: string | null) {
  accessToken = t;
}
export function onAuthLost(fn: () => void) {
  listeners.add(fn);
  return () => {
    listeners.delete(fn);
  };
}

export class ApiError extends Error {
  status: number;
  detail: unknown;
  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : Array.isArray(detail) ? "Invalid input" : `Request failed (${status})`);
    this.status = status;
    this.detail = detail;
  }
}

export async function refreshSession(): Promise<any | null> {
  const r = await fetch("/api/auth/refresh", { method: "POST", credentials: "include" });
  if (!r.ok) return null;
  const data = await r.json();
  accessToken = data.access_token;
  return data;
}

async function tryRefresh(): Promise<boolean> {
  if (!refreshing) refreshing = refreshSession().then((d) => !!d).finally(() => (refreshing = null));
  return refreshing;
}

type Opts = { method?: string; body?: unknown; form?: FormData; signal?: AbortSignal };

async function raw(path: string, opts: Opts = {}, retry = true): Promise<Response> {
  const headers: Record<string, string> = {};
  if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const r = await fetch(`/api${path}`, { method: opts.method ?? (body ? "POST" : "GET"), headers, body, credentials: "include", signal: opts.signal });
  if (r.status === 401 && retry && !path.startsWith("/auth/")) {
    if (await tryRefresh()) return raw(path, opts, false);
    listeners.forEach((fn) => fn());
  }
  return r;
}

export async function api<T = any>(path: string, opts: Opts = {}): Promise<T> {
  const r = await raw(path, opts);
  if (!r.ok) {
    let detail: unknown = r.statusText;
    try {
      detail = (await r.json()).detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(r.status, detail);
  }
  if (r.status === 204) return undefined as T;
  return r.json();
}

export async function apiBlob(path: string): Promise<Blob> {
  const r = await raw(path);
  if (!r.ok) throw new ApiError(r.status, r.statusText);
  return r.blob();
}

export async function downloadFile(path: string, filename: string) {
  const blob = await apiBlob(path);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export async function openOriginal(documentId: string, page?: number) {
  const blob = await apiBlob(`/documents/${documentId}/original`);
  const url = URL.createObjectURL(blob) + (page && blob.type === "application/pdf" ? `#page=${page}` : "");
  window.open(url, "_blank", "noopener");
}
