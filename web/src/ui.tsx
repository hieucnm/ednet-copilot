import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, type Claim, type Label, type LlmCall, type StreamEv, type Observation, type ToolCall, type Verification } from "./api";

export const money = (v: number) => (v < 0.01 ? `$${v.toFixed(5)}` : `$${v.toFixed(3)}`);
export const LABEL_TEXT: Record<string, string> = { supported: "Supported", contradicted: "Contradicted", not_found: "No evidence found", unchecked: "Not checked" };
export const LABEL_MARK: Record<string, string> = { supported: "✓", contradicted: "✕", not_found: "!", unchecked: "·" };

export function Pill({ tone, children, title }: { tone?: "ok" | "warn" | "bad" | "accent"; children: ReactNode; title?: string }) {
  return <span className={`pill ${tone ?? ""}`} title={title}>{children}</span>;
}
export function Verdict({ label }: { label: Label | "unchecked" }) {
  return <span className={`verdict ${label}`} title={LABEL_TEXT[label]} aria-label={LABEL_TEXT[label]}>{LABEL_MARK[label]}</span>;
}
export function DecisionPill({ d }: { d: string | null | undefined }) {
  if (!d) return null;
  const tone = d === "pass" ? "ok" : d === "flag" ? "warn" : "bad";
  const txt = d === "pass" ? "Verified: pass" : d === "flag" ? "Flagged for review" : "Blocked";
  return <Pill tone={tone}>{txt}</Pill>;
}

/** Shows [TOKENS] such as <PERSON_3> as chips so the masking is visible. */
export function Tokenized({ text }: { text: string }) {
  const parts = text.split(/(<[A-Z][A-Z_]*_\d+>)/g);
  return <>{parts.map((p, i) => (/^<[A-Z][A-Z_]*_\d+>$/.test(p) ? <span key={i} className="tok">{p.slice(1, -1)}</span> : <span key={i}>{p}</span>))}</>;
}

type Range = { s: number; e: number; strong?: boolean };
export function HighlightedText({ text, ranges, scrollTo }: { text: string; ranges: Range[]; scrollTo?: boolean }) {
  const ref = useRef<HTMLElement | null>(null);
  const segs = useMemo(() => {
    const cuts = new Set<number>([0, text.length]);
    ranges.forEach((r) => { cuts.add(Math.max(0, r.s)); cuts.add(Math.min(text.length, r.e)); });
    const pts = [...cuts].sort((a, b) => a - b);
    return pts.slice(0, -1).map((s, i) => {
      const e = pts[i + 1];
      const cover = ranges.filter((r) => r.s <= s && r.e >= e);
      return { s, e, hl: cover.length > 0, strong: cover.some((r) => r.strong) };
    });
  }, [text, ranges]);
  useEffect(() => { if (scrollTo && ref.current) ref.current.scrollIntoView({ block: "center", behavior: "smooth" }); }, [scrollTo, text, ranges]);
  let firstStrong = true;
  return (
    <div className="doc-text">
      {segs.map((g) => {
        const t = text.slice(g.s, g.e);
        if (!g.hl) return <span key={g.s}>{t}</span>;
        const attach = g.strong && firstStrong;
        if (attach) firstStrong = false;
        return <mark key={g.s} className={`hl ${g.strong ? "strong" : ""}`} ref={attach ? (el) => { ref.current = el; } : undefined}>{t}</mark>;
      })}
    </div>
  );
}

export function DocViewer({ docId, persona, spans, quote }: { docId: string; persona: string; spans?: [number, number][]; quote?: { start: number; end: number } | null }) {
  const [doc, setDoc] = useState<{ title: string; text: string; scope: string; trust: string; date: string } | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    setDoc(null); setErr(null);
    const load = docId.startsWith("transcript_") ? api.input(docId) : api.doc(docId, persona);
    load.then(setDoc).catch((e) => setErr(e.message));
  }, [docId, persona]);
  if (err) return <p className="muted">Cannot open this document: {err}. It may be outside your role's scope.</p>;
  if (!doc) return <p className="muted">Loading…</p>;
  const ranges: Range[] = [...(spans ?? []).map(([s, e]) => ({ s, e })), ...(quote ? [{ s: quote.start, e: quote.end, strong: true }] : [])];
  return (
    <div>
      <div className="row wrap" style={{ marginBottom: 10 }}>
        <strong>{doc.title}</strong><Pill>{doc.date}</Pill><Pill tone={doc.scope === "network" ? undefined : "warn"}>{doc.scope === "network" ? "network-wide" : `internal ${doc.scope.replace("inst:", "")}`}</Pill>
        {doc.trust !== "internal" && <Pill tone="bad">untrusted</Pill>}
      </div>
      <div className="legend" style={{ marginBottom: 8 }}><span><i style={{ background: "var(--hl)" }} />retrieved passage</span><span><i style={{ background: "var(--hl-strong)" }} />evidence quote</span></div>
      <HighlightedText text={doc.text} ranges={ranges} scrollTo />
    </div>
  );
}

export function ClaimCard({ claim, focus, onSource }: { claim: Claim; focus?: boolean; onSource?: (c: Claim) => void }) {
  const votes = Object.entries(claim.votes);
  return (
    <div className={`claim ${focus ? "focus" : ""}`} id={`claim-${claim.id}`}>
      <div className="row" style={{ alignItems: "flex-start" }}>
        <Verdict label={claim.label} />
        <div style={{ flex: 1 }}>
          <div>{claim.text}</div>
          <div className="row wrap" style={{ marginTop: 6 }}>
            <Pill tone={claim.label === "supported" ? "ok" : claim.label === "contradicted" ? "bad" : "warn"}>{LABEL_TEXT[claim.label]}</Pill>
            {claim.escalated && <Pill tone="accent" title="The first judge was not sure, so a panel was asked">escalated to panel</Pill>}
            {votes.length > 1 && votes.map(([m, v]) => <Pill key={m} title={m}>{m.split(":")[1]?.replace("claude-", "").replace("gpt-", "gpt ")}: {v.replace("_", " ")}</Pill>)}
          </div>
        </div>
      </div>
      {claim.quote
        ? <div className={`quote ${claim.quote_checked_by_code ? "" : "bad"}`}>
            “{claim.quote}”
            <div className="row" style={{ marginTop: 6 }}>
              {claim.quote_checked_by_code ? <Pill tone="ok" title="The system, not the model, checked that these exact words occur in the source">✓ quote found in source by code</Pill> : <Pill tone="bad">quote NOT found in sources: verdict downgraded</Pill>}
              {claim.where && onSource && <button className="btn sm" onClick={() => onSource(claim)}>Open in source</button>}
            </div>
          </div>
        : <div className="quote none">No supporting or conflicting passage was found in the retrieved sources.</div>}
    </div>
  );
}

export function VerificationSummary({ v }: { v: Verification }) {
  const n = (l: Label) => v.claims.filter((c) => c.label === l).length;
  return (
    <>
      <DecisionPill d={v.decision} />
      <span className="muted">{v.claims.length} claims</span>
      {n("supported") > 0 && <span className="row" style={{ gap: 4 }}><Verdict label="supported" />{n("supported")}</span>}
      {n("not_found") > 0 && <span className="row" style={{ gap: 4 }}><Verdict label="not_found" />{n("not_found")}</span>}
      {n("contradicted") > 0 && <span className="row" style={{ gap: 4 }}><Verdict label="contradicted" />{n("contradicted")}</span>}
      {v.judge_errors > 0 && <Pill tone="bad">judge error: failed closed</Pill>}
      {v.deterministic_flags.length > 0 && <Pill tone="warn" title={v.deterministic_flags.join("\n")}>{v.deterministic_flags.length} rule flags</Pill>}
    </>
  );
}

const TOOL_ICON: Record<string, string> = { search_documents: "🔎", get_document: "📄", list_documents: "🗂️", query_kpi: "📊", list_commitments: "🗂️", create_draft: "✍️" };
export function TraceSteps({ events, running }: { events: StreamEv[]; running: boolean }) {
  const calls = events.filter((e): e is ToolCall => e.type === "tool_call");
  const obs = new Map(events.filter((e): e is Observation => e.type === "observation").map((o) => [o.step, o]));
  const llm = events.filter((e): e is LlmCall => e.type === "llm_call");
  return (
    <div className="trace">
      {calls.map((c) => {
        const o = obs.get(c.step);
        const q = (c.args.query ?? c.args.doc_id ?? c.args.metric ?? "") as string;
        return (
          <div key={c.step} className={`trace-step ${o?.denied ? "denied" : ""}`}>
            <span className="ico">{TOOL_ICON[c.tool] ?? "🔧"}</span>
            <span><strong>{c.tool}</strong>{q ? <span className="muted"> · “{String(q).slice(0, 70)}”</span> : null}</span>
            <span className="spacer" />
            {!o ? <span className="spinner" /> : o.error ? <Pill tone="bad">{o.denied ? "denied by server" : "error"}: {o.error.slice(0, 60)}</Pill> : <Pill>{o.chars.toLocaleString()} chars</Pill>}
          </div>
        );
      })}
      {running && <div className="trace-step"><span className="spinner" /><span className="muted">{llm.length === 0 ? "Starting…" : `Working · ${llm.length} model call${llm.length > 1 ? "s" : ""} so far`}</span></div>}
    </div>
  );
}
