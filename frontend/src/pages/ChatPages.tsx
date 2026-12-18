import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BookOpen, ExternalLink, Filter, MessageSquarePlus, Send, Zap } from "lucide-react";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router-dom";
import { api, openOriginal } from "../api/client";
import type { Citation, Conversation, ConversationDetail, Message } from "../api/types";
import { PageView } from "../components/PageView";
import { Badge, Button, Card, Empty, ErrorNote, PageHeader, Spinner, Textarea } from "../components/ui";
import { useDocuments } from "./DocumentPages";
import { ClientHeader } from "./WorkspacePages";

/** Minimal, safe renderer: **bold**, "- " lists, paragraphs and [n] citation chips. No HTML injection. */
export function AnswerText({ text, onCite }: { text: string; onCite: (n: number) => void }) {
  const inline = (s: string, key: string): ReactNode[] =>
    s.split(/(\*\*[^*]+\*\*|\[\d+\])/g).filter(Boolean).map((part, i) => {
      const b = part.match(/^\*\*([^*]+)\*\*$/);
      if (b) return <strong key={key + i}>{b[1]}</strong>;
      const c = part.match(/^\[(\d+)\]$/);
      if (c) return <button key={key + i} onClick={() => onCite(Number(c[1]))} className="mx-0.5 rounded bg-brand-soft px-1 text-xs font-semibold text-brand hover:bg-brand hover:text-on-brand" aria-label={`Citation ${c[1]}`}>{c[1]}</button>;
      return <Fragment key={key + i}>{part}</Fragment>;
    });
  const blocks = text.split(/\n{2,}/);
  return (
    <div className="prose-answer text-sm leading-relaxed">
      {blocks.map((blk, bi) => {
        const lines = blk.split("\n");
        if (lines.every((l) => l.startsWith("- ") || !l.trim())) return <ul key={bi}>{lines.filter((l) => l.trim()).map((l, i) => <li key={i}>{inline(l.slice(2), `${bi}-${i}`)}</li>)}</ul>;
        return (
          <div key={bi} className="my-1.5">
            {lines.map((l, i) => l.startsWith("- ") ? <div key={i} className="ml-3">• {inline(l.slice(2), `${bi}-${i}`)}</div> : <p key={i}>{inline(l, `${bi}-${i}`)}</p>)}
          </div>
        );
      })}
    </div>
  );
}

const STATUS: Record<string, { tone: any; label: string }> = {
  answered: { tone: "good", label: "Answered from evidence" }, conflict: { tone: "warn", label: "Sources differ — both shown" },
  partial: { tone: "warn", label: "Partly answered" }, not_found: { tone: "neutral", label: "Not found" },
};

function CitationList({ cites, active }: { cites: Citation[]; active: number | null }) {
  if (!cites.length) return null;
  return (
    <div className="mt-3 space-y-1.5">
      {cites.map((c) => (
        <div key={c.id} id={`cit-${c.id}`} className={"rounded-xl border px-3 py-2 text-xs " + (active === c.rank ? "border-amber-400 bg-amber-50" : "border-line bg-stone-50")}>
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="rounded bg-brand px-1 font-semibold text-on-brand">{c.rank}</span>
            <span className="font-medium">{c.filename}</span><span className="text-muted">p.{c.page}</span>
            {c.section_path && <span className="truncate text-muted">· {c.section_path}</span>}
            <span className="ml-auto flex gap-2">
              <Link className="text-brand hover:underline" to={`/citations/${c.id}`}>Evidence</Link>
              <Link className="text-brand hover:underline" to={c.viewer_url}>Open at page</Link>
            </span>
          </div>
          <p className="mt-1 text-ink">“{c.quote}”</p>
        </div>
      ))}
    </div>
  );
}

function Bubble({ m }: { m: Message }) {
  const [active, setActive] = useState<number | null>(null);
  if (m.role === "user") return <div className="ml-auto max-w-[80%] rounded-2xl rounded-br-md bg-brand px-4 py-2.5 text-sm text-on-brand shadow-sm">{m.content}</div>;
  const st = STATUS[m.meta?.status] ?? STATUS.answered;
  return (
    <Card className="max-w-[92%] rounded-bl-md px-4 py-3">
      <div className="mb-1 flex flex-wrap items-center gap-2">
        <Badge tone={st.tone}>{st.label}</Badge>
        {m.meta?.cache?.status === "hit" && <Badge tone="info" title="Reused a cached result computed on the same index version"><Zap className="h-3 w-3" />cached</Badge>}
        {m.meta?.path && <span className="text-[11px] text-muted">via {m.meta.path === "roles" ? "extracted party blocks" : m.meta.path === "fields" ? "extracted invoice fields" : "clause-level search"}{m.meta.writer?.startsWith("llm") ? " · LLM-worded" : ""}</span>}
      </div>
      <AnswerText text={m.content} onCite={(n) => { setActive(n); const c = m.citations.find((x) => x.rank === n); c && document.getElementById(`cit-${c.id}`)?.scrollIntoView({ block: "nearest", behavior: "smooth" }); }} />
      {m.meta?.pending_note && <p className="mt-2 text-xs text-warn">{m.meta.pending_note}</p>}
      <CitationList cites={m.citations} active={active} />
    </Card>
  );
}

export function ChatPage() {
  const { id = "" } = useParams();
  const qc = useQueryClient();
  // Conversation state is keyed by client: switching clients always starts from a fresh, client-scoped context.
  const [convByClient, setConvByClient] = useState<Record<string, string | null>>({});
  const convId = convByClient[id] ?? null;
  const setConv = (c: string | null) => setConvByClient((m) => ({ ...m, [id]: c }));
  const [q, setQ] = useState("");
  const [filterOpen, setFilterOpen] = useState(false);
  const [docFilter, setDocFilter] = useState<string[]>([]);
  useEffect(() => { setDocFilter([]); setQ(""); }, [id]);
  const convs = useQuery({ queryKey: ["conversations", id], queryFn: () => api<Conversation[]>(`/clients/${id}/conversations`) });
  const conv = useQuery({ queryKey: ["conversation", convId], enabled: !!convId, queryFn: () => api<ConversationDetail>(`/conversations/${convId}`) });
  const docs = useDocuments(id);
  const ready = (docs.data ?? []).filter((d) => d.status === "READY");
  const pending = (docs.data ?? []).filter((d) => d.status === "QUEUED" || d.status === "PROCESSING").length;
  const [optimistic, setOptimistic] = useState<string | null>(null);
  const ask = useMutation({
    mutationFn: (question: string) => api<{ conversation_id: string; message: Message }>(`/clients/${id}/chat`, { body: { question, conversation_id: convId, document_ids: docFilter.length ? docFilter : null } }),
    onMutate: (question) => setOptimistic(question),
    onSuccess: (r) => { setConv(r.conversation_id); qc.invalidateQueries({ queryKey: ["conversation", r.conversation_id] }); qc.invalidateQueries({ queryKey: ["conversations", id] }); setQ(""); },
    onSettled: () => setOptimistic(null),
  });
  // A question handed over from the AI Assistant page is asked once, then cleared from history state.
  const loc = useLocation();
  const navTo = useNavigate();
  const handed = useRef(false);
  useEffect(() => {
    const first = (loc.state as { ask?: string } | null)?.ask?.trim();
    if (!first || handed.current) return;
    handed.current = true;
    navTo(loc.pathname, { replace: true, state: null });
    ask.mutate(first);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const end = useRef<HTMLDivElement>(null);
  // Block body on purpose: newer browsers return a Promise from scrollIntoView, and an effect must return
  // nothing or a cleanup function (returning the Promise crashed the page after each answer).
  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth" });
  }, [conv.data, optimistic]);
  const messages = conv.data?.messages ?? [];
  const submit = () => q.trim() && !ask.isPending && ask.mutate(q.trim());
  return (
    <>
      <ClientHeader id={id} title="Ask" />
      <div className="grid gap-4 lg:grid-cols-[220px_1fr]">
        <Card className="self-start p-2">
          <Button variant="secondary" size="sm" className="w-full" onClick={() => setConv(null)}><MessageSquarePlus className="h-4 w-4" />New conversation</Button>
          <ul className="mt-2 max-h-[60vh] space-y-0.5 overflow-auto">
            {(convs.data ?? []).map((c) => (
              <li key={c.id}><button onClick={() => setConv(c.id)} className={"w-full truncate rounded-lg px-2.5 py-2 text-left text-sm " + (c.id === convId ? "bg-brand-soft text-brand" : "hover:bg-stone-100")}>{c.title}</button></li>
            ))}
          </ul>
        </Card>
        <div className="flex min-h-[60vh] flex-col">
          <div className="mb-2 text-xs text-muted">Searching {docFilter.length ? `${docFilter.length} selected` : `all ${ready.length} READY`} document(s) in this workspace only.{pending > 0 && ` ${pending} still processing — not yet searchable.`}</div>
          <div className="flex-1 space-y-3">
            {!convId && !optimistic && (
              <Empty icon={<BookOpen />} title="Ask about this client's documents">
                Answers quote the documents with page citations. If the evidence is missing you will see “Not found in the indexed documents.” Try: “Who supplied the steel?”, “What is the total of the timber invoice?”, “What is the claim deadline for delayed temperature-controlled shipments?”
              </Empty>
            )}
            {conv.isLoading && <Spinner />}
            {messages.map((m) => <Bubble key={m.id} m={m} />)}
            {optimistic && <><div className="ml-auto max-w-[80%] rounded-2xl rounded-br-md bg-brand px-4 py-2.5 text-sm text-on-brand shadow-sm">{optimistic}</div><Spinner label="Searching evidence" /></>}
            <ErrorNote error={ask.error} />
            <div ref={end} />
          </div>
          <div className="sticky bottom-0 mt-3 bg-paper pt-2">
            {filterOpen && (
              <Card className="mb-2 max-h-40 overflow-auto p-2 text-sm">
                {ready.map((d) => (
                  <label key={d.id} className="flex items-center gap-2 py-0.5"><input type="checkbox" checked={docFilter.includes(d.id)} onChange={(e) => setDocFilter(e.target.checked ? [...docFilter, d.id] : docFilter.filter((x) => x !== d.id))} />{d.filename}</label>
                ))}
                {!ready.length && <p className="text-muted">No READY documents.</p>}
              </Card>
            )}
            <div className="flex items-end gap-2">
              <Button variant={docFilter.length ? "primary" : "secondary"} aria-label="Limit to documents" onClick={() => setFilterOpen(!filterOpen)}><Filter className="h-4 w-4" /></Button>
              <Textarea rows={2} value={q} placeholder="Ask a question about this client's documents…" onChange={(e) => setQ(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); } }} />
              <Button onClick={submit} loading={ask.isPending} disabled={!q.trim()} aria-label="Send"><Send className="h-4 w-4" /></Button>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}

export function CitationPage() {
  const { citationId = "" } = useParams();
  const cit = useQuery({ queryKey: ["citation", citationId], queryFn: () => api<Citation>(`/citations/${citationId}`) });
  const ex = useQuery({ queryKey: ["extraction", cit.data?.document_id], enabled: !!cit.data, queryFn: () => api<any>(`/documents/${cit.data!.document_id}/extraction`) });
  if (cit.isLoading) return <Spinner />;
  if (cit.error) return <ErrorNote error={cit.error} />;
  const c = cit.data!;
  const pg = ex.data?.pages.find((p: any) => p.page === c.page);
  return (
    <>
      <PageHeader crumbs="Evidence" title={c.filename} sub={<>Page {c.page}{c.section_path && <> · {c.section_path}</>}{c.score != null && <> · relevance {c.score.toFixed(2)}</>}</>}
        actions={<><Link to={c.viewer_url}><Button variant="secondary" size="sm">Open in page viewer</Button></Link><Button size="sm" onClick={() => openOriginal(c.document_id, c.page)}><ExternalLink className="h-3.5 w-3.5" />Original at p.{c.page}</Button></>} />
      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          <Card className="p-4"><h2 className="mb-1 text-xs font-medium uppercase tracking-wide text-muted">Cited passage</h2><p className="text-sm">“{c.quote}”</p></Card>
          <Card className="p-4"><h2 className="mb-1 text-xs font-medium uppercase tracking-wide text-muted">Surrounding context</h2><p className="whitespace-pre-wrap text-sm text-muted">{c.context_text || "—"}</p></Card>
        </div>
        <PageView imagePath={pg?.image_url ?? null} alt={`Page ${c.page}`} highlights={c.bbox ? [{ bbox: c.bbox, tone: "focus", label: c.quote }] : []} />
      </div>
    </>
  );
}
