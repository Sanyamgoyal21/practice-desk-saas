import {
  Activity, ArrowRight, BarChart3, Bell, BookOpen, Building2, CheckCircle2, FileSearch, Fingerprint, Layers, Loader2, MessageSquareQuote, Palette, PenLine,
  RefreshCcw, ScanLine, ShieldCheck, Sparkles, TriangleAlert, Upload, XCircle,
} from "lucide-react";
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { Logo } from "../components/Layout";
import { useAuth } from "../lib/auth";
import { ACCENTS } from "../lib/theme";

/* ------------------------------------------------------------------ sample tape (fictional demo data) */

type TapeLine = {
  text: string;
  right?: string;
  kind?: "head" | "muted" | "item" | "rule" | "total" | "hand" | "field";
  field?: string; // id of the extracted field this line produces
};

const TAPE: TapeLine[] = [
  { text: "CEDARLINE TIMBER CO.", kind: "head", field: "vendor" },
  { text: "Sawmill Road, Haldwani", kind: "muted" },
  { text: "GSTIN 05DEMOX0205C1ZX", kind: "field", field: "gstin" },
  { text: "", kind: "rule" },
  { text: "TAX INVOICE", kind: "head" },
  { text: "Invoice no.", right: "CT-205", kind: "field", field: "number" },
  { text: "Date", right: "02 Dec 2026", kind: "field", field: "date" },
  { text: "Bill to", right: "Juniper Transit", kind: "field", field: "billto" },
  { text: "", kind: "rule" },
  { text: "Teak planks 2.4m ×40", right: "38,400.00", kind: "item", field: "items" },
  { text: "Sal beams 4m ×12", right: "52,560.00", kind: "item", field: "items" },
  { text: "Pine battens ×220", right: "19,140.00", kind: "item", field: "items" },
  { text: "Plywood 18mm ×60", right: "61,200.00", kind: "item", field: "items" },
  { text: "Marine ply 12mm ×35", right: "40,250.00", kind: "item", field: "items" },
  { text: "… 19 more rows", kind: "muted" },
  { text: "recheck freight?", kind: "hand", field: "note" },
  { text: "", kind: "rule" },
  { text: "Freight", right: "4,800.00", kind: "item" },
  { text: "CGST + SGST 18%", right: "41,766.48", kind: "item" },
  { text: "TOTAL", right: "273,877.48", kind: "total", field: "total" },
  { text: "", kind: "rule" },
  { text: "Thank you for your business", kind: "muted" },
];

type Field = { id: string; label: string; value: string; meta: string; tone?: "warn" | "hand" };
const FIELDS: Field[] = [
  { id: "vendor", label: "Seller", value: "Cedarline Timber Co.", meta: "p.1 · seller block · native 0.99" },
  { id: "gstin", label: "Seller GSTIN", value: "05DEMOX0205C1ZX", meta: "p.1 · kept with the seller, not the buyer" },
  { id: "number", label: "Invoice no.", value: "CT-205", meta: "p.1 · label/value · 0.98" },
  { id: "date", label: "Invoice date", value: "2026-12-02", meta: "p.1 · normalised from “02 Dec 2026”" },
  { id: "billto", label: "Bill to", value: "Juniper Transit", meta: "p.1 · bill-to block" },
  { id: "items", label: "Line items", value: "24 rows · qty · rate · amount", meta: "p.1 · each row with its own box" },
  { id: "note", label: "Handwritten note", value: "“recheck freight?”", meta: "pen ink · flagged for review, never auto-corrected", tone: "hand" },
  { id: "total", label: "Printed total", value: "273,877.48", meta: "rows + tax add up to 273,802.48 · Δ 75.00 reported", tone: "warn" },
];

const STAGES = [
  { kicker: "01 · Upload", title: "Drop in the paper trail.", body: "Scans, photos and PDFs land in a client workspace and queue for background processing. Nothing blocks the desk." },
  { kicker: "02 · Read", title: "Every line read — even the pen marks.", body: "Native text where it exists, OCR where it doesn't. Rotated pages are straightened, faint scans lifted, handwriting flagged instead of guessed." },
  { kicker: "03 · Extract", title: "Every number keeps its page.", body: "Seller, bill-to, GSTIN, line items and totals come out as structured data, each tied to its document, page and region." },
  { kicker: "04 · Ask", title: "Ask a question, get the page back.", body: "Answers quote the evidence with citations that open the original. If the documents don't say it, Practice Desk says so." },
];

const LINE_H = 30; // px, every tape line has the same height so the scan position maps to a line index

/* ------------------------------------------------------------------ scroll progress */

function useScrollProgress(ref: React.RefObject<HTMLElement | null>) {
  const [p, setP] = useState(0);
  useEffect(() => {
    const reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (reduce) {
      setP(1);
      return;
    }
    let raf = 0;
    const update = () => {
      raf = 0;
      const el = ref.current;
      if (!el) return;
      const r = el.getBoundingClientRect();
      const span = r.height - window.innerHeight;
      setP(Math.min(1, Math.max(0, -r.top / (span || 1))));
    };
    const onScroll = () => {
      if (!raf) raf = requestAnimationFrame(update);
    };
    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll);
    return () => {
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
      if (raf) cancelAnimationFrame(raf);
    };
  }, [ref]);
  return p;
}

/* ------------------------------------------------------------------ the 3D tape */

function Tape({ p }: { p: number }) {
  const read = Math.min(1, p / 0.8); // the last fifth of the scroll is for the answer
  const scanned = read * TAPE.length; // lines above this index have passed the scanner
  const shift = read * TAPE.length * LINE_H;
  const tilt = 34 - 24 * read;
  const twist = -12 + 9 * read;
  const style: CSSProperties = {
    transform: `translateY(${130 - shift}px) rotateX(${tilt}deg) rotateZ(${twist}deg)`,
  };
  return (
    <div className="landing-stage" aria-hidden="true">
      <div className="landing-roll" />
      <div className="landing-feed">
      <div className="landing-tape" style={style}>
        <div className="landing-tape-teeth" />
        {TAPE.map((l, i) => {
          const done = i < scanned;
          const active = done && i > scanned - 1.6;
          return (
            <div
              key={i}
              className={[
                "landing-line",
                `is-${l.kind ?? "text"}`,
                done && l.field ? "is-captured" : "",
                active ? "is-active" : "",
              ].join(" ")}
              style={{ height: LINE_H }}
            >
              {l.kind === "rule" ? <span className="landing-rule" /> : (
                <>
                  <span className="truncate">{l.text}</span>
                  {l.right && <span className="tabular-nums">{l.right}</span>}
                </>
              )}
            </div>
          );
        })}
        <div className="landing-tape-teeth is-bottom" />
      </div>
      <div className="landing-scanner">
        <span>reading p.1</span>
      </div>
      </div>
    </div>
  );
}

function FieldPanel({ p }: { p: number }) {
  const read = Math.min(1, p / 0.8);
  const scanned = read * TAPE.length;
  const seen = new Set(TAPE.filter((_, i) => i < scanned).map((l) => l.field).filter(Boolean) as string[]);
  const answer = p > 0.84;
  return (
    <div className="space-y-1.5">
      <div className="mb-2 flex items-center gap-2 text-[11px] font-semibold uppercase tracking-[0.16em] text-muted">
        <Layers className="h-3.5 w-3.5" /> Extracted, with provenance
      </div>
      {FIELDS.map((f) => {
        const on = seen.has(f.id);
        return (
          <div key={f.id} className={"landing-chip " + (on ? "is-on" : "") + (f.tone ? ` is-${f.tone}` : "")}>
            <div className="flex items-baseline justify-between gap-3">
              <span className="text-[11px] font-medium uppercase tracking-wider text-muted">{f.label}</span>
              {f.tone === "warn" && <TriangleAlert className="h-3.5 w-3.5 shrink-0 text-warn" />}
              {f.tone === "hand" && <PenLine className="h-3.5 w-3.5 shrink-0 text-[#2b4fa3]" />}
            </div>
            <div className="truncate text-sm font-semibold">{f.value}</div>
            <div className="truncate text-[11px] text-muted">{f.meta}</div>
          </div>
        );
      })}
      <div className={"landing-answer " + (answer ? "is-on" : "")}>
        <div className="text-[11px] font-medium text-white/70">Ask · Juniper Transit</div>
        <div className="mt-1 text-sm">What is the timber invoice total?</div>
        <div className="mt-2 rounded-md bg-white/10 p-2 text-[13px] leading-snug">
          <b>273,877.48</b> as printed <span className="landing-cite">1</span>. The rows and tax add up to 273,802.48, so a
          75.00 difference is reported — not corrected.
        </div>
      </div>
    </div>
  );
}

function TapeHero() {
  const ref = useRef<HTMLElement>(null);
  const p = useScrollProgress(ref);
  const stage = Math.min(STAGES.length - 1, Math.floor(p * STAGES.length * 0.999));
  return (
    <section ref={ref} className="relative" style={{ height: "330vh" }}>
      <div className="sticky top-0 flex h-screen items-center overflow-hidden pt-14">
        <div className="landing-glow" />
        <div className="mx-auto grid w-full max-w-7xl items-center gap-8 px-6 lg:grid-cols-[1.05fr_1fr_0.9fr]">
          {/* left: the story */}
          <div className="relative z-10">
            <div className="mb-5 inline-flex items-center gap-2 rounded-full border border-line bg-white/70 px-3 py-1 text-xs text-muted backdrop-blur">
              <Sparkles className="h-3.5 w-3.5 text-brand" /> Document intelligence for accounting firms
            </div>
            <div className="relative min-h-[16rem]">
              {STAGES.map((s, i) => (
                <div key={s.kicker} className={"landing-copy " + (i === stage ? "is-on" : "")}>
                  <div className="mb-3 font-mono text-xs uppercase tracking-[0.2em] text-brand">{s.kicker}</div>
                  <h1 className="font-display text-4xl leading-[1.05] tracking-tight text-ink md:text-5xl">{s.title}</h1>
                  <p className="mt-4 max-w-md text-[15px] leading-relaxed text-muted">{s.body}</p>
                </div>
              ))}
            </div>
            <div className="mt-6 flex flex-wrap items-center gap-3">
              <CTA />
            </div>
            <div className="mt-8 flex gap-1.5" aria-hidden="true">
              {STAGES.map((s, i) => (
                <span key={s.kicker} className={"h-1 rounded-full transition-all duration-500 " + (i <= stage ? "w-8 bg-brand" : "w-4 bg-line")} />
              ))}
            </div>
          </div>
          {/* centre: the tape */}
          <div className="relative hidden h-[78vh] md:block">
            <Tape p={p} />
          </div>
          {/* right: what came out */}
          <div className="relative z-10 hidden lg:block">
            <FieldPanel p={p} />
          </div>
        </div>
        <div className={"landing-scrollhint " + (p > 0.03 ? "opacity-0" : "")}>scroll to read the invoice ↓</div>
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ the desk (illustrative dashboard preview) */

const PREVIEW_STATS = [
  { label: "Client workspaces", value: "4", delta: "+1 this week", cls: "bg-emerald-50 text-emerald-700" },
  { label: "Ready documents", value: "14", delta: "+6 this week", cls: "bg-teal-50 text-teal-700" },
  { label: "In progress", value: "2", delta: "queued safely", cls: "bg-amber-50 text-amber-700" },
  { label: "Failed", value: "1", delta: "reason shown", cls: "bg-rose-50 text-rose-700" },
];
const PREVIEW_ROWS: [string, string, "ready" | "processing" | "failed"][] = [
  ["timber_handwritten_scan.pdf", "Juniper Transit", "ready"],
  ["vendor_agreement_24_pages.pdf", "Cedar Fulfilment", "ready"],
  ["steel_distributor_invoice.pdf", "Meridian Venue Works", "processing"],
  ["corrupted_invoice.pdf", "Intake Lab", "failed"],
];

function PreviewPill({ s }: { s: "ready" | "processing" | "failed" }) {
  if (s === "ready") return <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-semibold text-emerald-700"><CheckCircle2 className="h-3 w-3" />READY</span>;
  if (s === "failed") return <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-[10px] font-semibold text-rose-700"><XCircle className="h-3 w-3" />FAILED</span>;
  return <span className="inline-flex items-center gap-1 rounded-full bg-sky-50 px-2 py-0.5 text-[10px] font-semibold text-sky-700"><Loader2 className="h-3 w-3 animate-spin motion-reduce:animate-none" />PROCESSING</span>;
}

function DashboardPreview() {
  return (
    <div aria-hidden className="rounded-3xl border border-line bg-white p-4 shadow-[0_30px_60px_-30px_rgba(28,35,33,0.35)] sm:p-5">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2 text-sm font-semibold"><Logo /> Dashboard</div>
        <div className="flex items-center gap-2 text-muted"><Bell className="h-4 w-4" /><span className="grid h-7 w-7 place-items-center rounded-full bg-brand text-xs font-semibold text-white">A</span></div>
      </div>
      <div className="mt-4 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        {PREVIEW_STATS.map((c) => (
          <div key={c.label} className={"rounded-2xl p-3 " + c.cls}>
            <div className="text-[10px] font-medium opacity-80">{c.label}</div>
            <div className="mt-1 text-xl font-bold">{c.value}</div>
            <div className="text-[10px] opacity-80">{c.delta}</div>
          </div>
        ))}
      </div>
      <div className="mt-4 rounded-2xl border border-line">
        <div className="border-b border-line px-3 py-2 text-xs font-semibold">Recent uploads</div>
        {PREVIEW_ROWS.map(([f, c, st]) => (
          <div key={f} className="flex items-center gap-3 border-b border-line/60 px-3 py-2 last:border-0">
            <div className="min-w-0 flex-1">
              <div className="truncate text-xs font-medium">{f}</div>
              <div className="truncate text-[10px] text-muted">{c}</div>
            </div>
            <PreviewPill s={st} />
          </div>
        ))}
      </div>
      <div className="mt-4 flex items-center justify-between rounded-2xl bg-paper px-3 py-2.5">
        <span className="text-xs font-medium">Accent</span>
        <span className="flex gap-1.5">
          {ACCENTS.map((a) => <span key={a.id} className="h-4 w-4 rounded-full ring-1 ring-black/5" style={{ background: a.light }} />)}
        </span>
      </div>
    </div>
  );
}

function DeskSection() {
  const items: [ReactNode, string, string][] = [
    [<BarChart3 key="a" className="h-5 w-5" />, "Dashboard", "Workspaces, ready, in-progress and failed documents with week-over-week change, recent uploads and a status chart."],
    [<Loader2 key="b" className="h-5 w-5" />, "Processing Jobs", "Every queued, running and failed job across the firm, with the failed stage and a safe retry."],
    [<FileSearch key="c" className="h-5 w-5" />, "Documents & AI Assistant", "Search documents across workspaces, or pick a client and ask — answers stay inside that client."],
    [<Activity key="d" className="h-5 w-5" />, "Reports & Activity", "Uploads over 14 days, by type and by workspace, a CSV export, and a timeline of who did what."],
    [<Palette key="e" className="h-5 w-5" />, "Make it yours", "Light, dark or automatic, eight accent colours and adjustable text size, in an iPhone-style settings page."],
  ];
  return (
    <section id="desk" className="mx-auto max-w-7xl px-6 py-24">
      <div className="grid items-center gap-12 lg:grid-cols-2">
        <div>
          <div className="font-mono text-xs uppercase tracking-[0.2em] text-brand">The desk</div>
          <h2 className="font-display mt-3 text-3xl tracking-tight md:text-4xl">One view of the whole firm — only what you're allowed to see.</h2>
          <p className="mt-4 max-w-lg text-[15px] leading-relaxed text-muted">
            Partners see every workspace. Accountants see the clients they're assigned to. The server decides, for every list and every number.
          </p>
          <ul className="mt-8 space-y-5">
            {items.map(([icon, t, d]) => (
              <li key={t} className="flex gap-4">
                <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-brand/10 text-brand">{icon}</span>
                <div>
                  <div className="font-semibold">{t}</div>
                  <div className="mt-0.5 text-sm leading-relaxed text-muted">{d}</div>
                </div>
              </li>
            ))}
          </ul>
        </div>
        <DashboardPreview />
      </div>
    </section>
  );
}

/* ------------------------------------------------------------------ rest of the page */

function CTA({ invert }: { invert?: boolean }) {
  const { user } = useAuth();
  if (user) {
    return (
      <Link to="/" className={"landing-btn " + (invert ? "is-invert" : "")}>
        Open your desk <ArrowRight className="h-4 w-4" />
      </Link>
    );
  }
  return (
    <>
      <Link to="/login" className={"landing-btn " + (invert ? "is-invert" : "")}>
        Sign in <ArrowRight className="h-4 w-4" />
      </Link>
      <Link to="/register" className={"landing-btn-ghost " + (invert ? "text-white/90 hover:text-white" : "")}>
        Start a firm workspace
      </Link>
    </>
  );
}

function Step({ icon, n, title, children }: { icon: ReactNode; n: string; title: string; children: ReactNode }) {
  return (
    <div className="relative rounded-2xl border border-line bg-white p-6 shadow-[0_1px_0_rgba(0,0,0,0.03)]">
      <div className="mb-4 flex items-center justify-between">
        <div className="grid h-10 w-10 place-items-center rounded-xl bg-brand-soft text-brand">{icon}</div>
        <span className="font-mono text-xs text-muted">{n}</span>
      </div>
      <h3 className="text-lg font-semibold">{title}</h3>
      <p className="mt-2 text-sm leading-relaxed text-muted">{children}</p>
    </div>
  );
}

function Feature({ icon, title, children }: { icon: ReactNode; title: string; children: ReactNode }) {
  return (
    <div className="group rounded-2xl border border-line bg-paper p-5 transition-colors hover:bg-white">
      <div className="mb-3 text-brand">{icon}</div>
      <h3 className="font-semibold">{title}</h3>
      <p className="mt-1.5 text-sm leading-relaxed text-muted">{children}</p>
    </div>
  );
}

export function LandingPage() {
  return (
    <div className="landing min-h-screen bg-paper text-ink">
      <header className="fixed inset-x-0 top-0 z-30 border-b border-line/60 bg-paper/75 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-6 px-6">
          <Link to="/welcome" className="flex items-center gap-2 font-semibold">
            <Logo /> Practice Desk
          </Link>
          <nav className="hidden gap-5 text-sm text-muted md:flex">
            <a href="#how" className="hover:text-ink">How it works</a>
            <a href="#features" className="hover:text-ink">Features</a>
            <a href="#desk" className="hover:text-ink">The desk</a>
            <a href="#security" className="hover:text-ink">Security</a>
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <CTA />
          </div>
        </div>
      </header>

      <TapeHero />

      <section id="how" className="mx-auto max-w-7xl px-6 py-24">
        <div className="max-w-2xl">
          <div className="font-mono text-xs uppercase tracking-[0.2em] text-brand">How it works</div>
          <h2 className="font-display mt-3 text-3xl tracking-tight md:text-4xl">From a shoebox of paper to answers you can defend.</h2>
        </div>
        <div className="mt-10 grid gap-4 md:grid-cols-3">
          <Step icon={<Upload className="h-5 w-5" />} n="01" title="Upload to a client workspace">
            PDF, PNG or JPEG, many at once. Duplicates are recognised by fingerprint, and failed files say exactly why.
          </Step>
          <Step icon={<ScanLine className="h-5 w-5" />} n="02" title="Processed in the background">
            Native text or OCR, layout, tables, parties and totals — queued, retried safely, never blocking the people still working.
          </Step>
          <Step icon={<MessageSquareQuote className="h-5 w-5" />} n="03" title="Ask with citations">
            Every answer cites page and region, opens the original, and says “Not found in the indexed documents.” when the evidence isn't there.
          </Step>
        </div>
      </section>

      <section id="features" className="border-y border-line bg-white/60">
        <div className="mx-auto max-w-7xl px-6 py-24">
          <div className="max-w-2xl">
            <div className="font-mono text-xs uppercase tracking-[0.2em] text-brand">Built for the desk</div>
            <h2 className="font-display mt-3 text-3xl tracking-tight md:text-4xl">Careful where it counts.</h2>
          </div>
          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            <Feature icon={<Building2 className="h-5 w-5" />} title="Seller ≠ manufacturer ≠ registrant">
              Each party block keeps its own name and GSTIN, so a distributor's number is never handed to the mill that made the goods.
            </Feature>
            <Feature icon={<PenLine className="h-5 w-5" />} title="Handwriting, flagged">
              Legible notes are read; ambiguous marks are kept as warnings with their location — never silently “fixed”.
            </Feature>
            <Feature icon={<TriangleAlert className="h-5 w-5" />} title="Totals reconciled, not rewritten">
              Rows, tax and printed totals are checked. A mismatch is reported with the difference, and the printed value stays as printed.
            </Feature>
            <Feature icon={<FileSearch className="h-5 w-5" />} title="Clause-level search">
              Long agreements are searched clause by clause, so a 24-page contract returns Schedule C §13.2 — not the generic rule on page 1.
            </Feature>
            <Feature icon={<BookOpen className="h-5 w-5" />} title="Conflicts shown side by side">
              When documents disagree, both values appear with their citations, along with any override or amendment language.
            </Feature>
            <Feature icon={<RefreshCcw className="h-5 w-5" />} title="Fast repeat questions">
              Repeat questions are answered from a cache scoped to the client — and refreshed the moment a document changes.
            </Feature>
          </div>
        </div>
      </section>

      <DeskSection />

      <section id="security" className="border-t border-line bg-white/60">
        <div className="mx-auto max-w-7xl px-6 py-24">
        <div className="grid items-center gap-10 lg:grid-cols-2">
          <div>
            <div className="font-mono text-xs uppercase tracking-[0.2em] text-brand">Isolation by design</div>
            <h2 className="font-display mt-3 text-3xl tracking-tight md:text-4xl">One firm never sees another. One client never sees the next.</h2>
            <p className="mt-4 max-w-lg text-[15px] leading-relaxed text-muted">
              Firm and client access is checked on the server for every request. Accountants see only the clients they're assigned to,
              client users only their own workspace, and every chat starts fresh inside the selected client.
            </p>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            {[
              [<ShieldCheck key="a" className="h-5 w-5" />, "Server-side tenancy", "Firm from the signed session, never from the browser."],
              [<Fingerprint key="b" className="h-5 w-5" />, "Roles that mean it", "Owner, admin, accountant and client user."],
              [<Layers key="c" className="h-5 w-5" />, "Originals preserved", "Source files kept untouched and opened at the cited page."],
              [<Sparkles key="d" className="h-5 w-5" />, "Grounded AI", "The model words answers only from cited evidence."],
            ].map(([icon, t, d]) => (
              <div key={t as string} className="rounded-2xl border border-line bg-white p-5">
                <div className="text-brand">{icon}</div>
                <div className="mt-3 font-semibold">{t}</div>
                <div className="mt-1 text-sm text-muted">{d}</div>
              </div>
            ))}
          </div>
        </div>
        </div>
      </section>

      <section className="px-6 py-24">
        <div className="landing-cta mx-auto max-w-7xl overflow-hidden rounded-3xl px-8 py-14 text-white md:px-14">
          <h2 className="font-display max-w-2xl text-3xl tracking-tight md:text-4xl">Bring the paper. Keep the proof.</h2>
          <p className="mt-3 max-w-xl text-white/75">Set up a firm, add a client, upload last month's invoices and ask your first question in minutes.</p>
          <div className="mt-8 flex flex-wrap gap-3">
            <CTA invert />
          </div>
        </div>
      </section>

      <footer className="border-t border-line">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-6 py-6 text-xs text-muted">
          <span>© {new Date().getFullYear()} Practice Desk</span>
          <span>Demo built for the UBI SDE take-home — not an official UBI service. The sample invoice and dashboard preview are fictional demo data.</span>
        </div>
      </footer>
    </div>
  );
}
