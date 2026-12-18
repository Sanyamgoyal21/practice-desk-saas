import { useEffect, useState } from "react";
import { apiBlob } from "../api/client";
import type { BBox } from "../api/types";
import { Spinner } from "./ui";

/** Fetches an authenticated image (Authorization header) and shows it through an object URL. */
export function useAuthImage(path: string | null) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!path) return;
    let revoked = false;
    let objectUrl: string | null = null;
    setUrl(null);
    setError(null);
    apiBlob(path.replace(/^\/api/, ""))
      .then((b) => {
        if (revoked) return;
        objectUrl = URL.createObjectURL(b);
        setUrl(objectUrl);
      })
      .catch((e) => setError(String(e?.message ?? e)));
    return () => {
      revoked = true;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [path]);
  return { url, error };
}

export interface Highlight { bbox: BBox; tone?: "focus" | "warn" | "field"; label?: string; onClick?: () => void }

/** A rendered page with normalised (0..1) bounding boxes drawn on top. */
export function PageView({ imagePath, highlights = [], alt }: { imagePath: string | null; highlights?: Highlight[]; alt: string }) {
  const { url, error } = useAuthImage(imagePath);
  useEffect(() => {
    const el = document.querySelector('[data-hl="focus"]');
    if (el) el.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [url, highlights]);
  if (!imagePath) return <div className="p-6 text-sm text-muted">No page image available.</div>;
  if (error) return <div className="p-6 text-sm text-bad">Could not load page image: {error}</div>;
  if (!url) return <Spinner label="Rendering page" />;
  return (
    <div className="relative inline-block w-full select-none">
      <img src={url} alt={alt} className="block w-full rounded border border-line bg-surface" />
      {highlights.map((h, i) => (
        <button
          key={i}
          type="button"
          data-hl={h.tone ?? "field"}
          title={h.label}
          onClick={h.onClick}
          className={
            "absolute rounded-sm border-2 " +
            (h.tone === "focus" ? "border-amber-500 bg-amber-300/30 ring-2 ring-amber-400/40" : h.tone === "warn" ? "border-red-500/80 bg-red-400/15" : "border-sky-600/70 bg-sky-400/10 hover:bg-sky-400/25")
          }
          style={{ left: `${h.bbox[0] * 100}%`, top: `${h.bbox[1] * 100}%`, width: `${(h.bbox[2] - h.bbox[0]) * 100}%`, height: `${(h.bbox[3] - h.bbox[1]) * 100}%` }}
        />
      ))}
    </div>
  );
}
