import { useCallback, useEffect, useMemo, useState } from "react";
import { api, stream, type AuditEvent, type CompareResult, type KPI, type LedgerEntry, type TaskMeta } from "./api";
import { Pill, money } from "./ui";
import { KpiCatalog } from "./Governance";

// ------------------------------------------------------------------ Network: KPI + commitments
export function Network({ onOpenDoc, persona, toast }: { onOpenDoc: (id: string) => void; persona: string; toast: (m: string, bad?: boolean) => void }) {
  const [kpi, setKpi] = useState<KPI | null>(null);
  const [led, setLed] = useState<LedgerEntry[]>([]);
  const [filter, setFilter] = useState<"all" | "overdue" | "open" | "done" | "approved">("all");
  const [prog, setProg] = useState("P1");
  const [quarter, setQuarter] = useState("2026Q2");
  useEffect(() => { api.kpi().then(setKpi); api.ledger().then(setLed); }, []);
  const rates = useMemo(() => {
    if (!kpi) return [];
    return Object.entries(kpi.programs).map(([pid, name]) => ({
      name, qs: ["2026Q1", "2026Q2", "2026Q3"].map((q) => {
        const rows = kpi.rows.filter((r) => r.program_id === pid && r.quarter === q);
        const e = rows.reduce((s, r) => s + r.enrolled, 0), c = rows.reduce((s, r) => s + r.completed, 0);
        return { q, rate: e ? (100 * c) / e : 0, e };
      }),
    }));
  }, [kpi]);
  const byInst = useMemo(() => (kpi ? kpi.rows.filter((r) => r.program_id === prog && r.quarter === quarter).sort((a, b) => b.enrolled - a.enrolled) : []), [kpi, prog, quarter]);
  const maxE = Math.max(1, ...byInst.map((r) => r.enrolled));
  const shown = led.filter((e) => (filter === "all" ? true : filter === "overdue" ? e.overdue : filter === "approved" ? e.approved_by !== "(seed)" : e.status === filter));
  const overdueN = led.filter((e) => e.overdue).length;

  return (
    <div className="page">
      <div className="page-head"><h2>Network</h2><p>Programme results and the commitment ledger. Only released, human-approved minutes add to the ledger.</p></div>
      <KpiCatalog persona={persona} toast={toast} />
      <div className="grid2">
        <div className="card" style={{ padding: 16 }}>
          <strong>Completion rate by programme</strong>
          <div className="legend" style={{ margin: "8px 0" }}><span><i style={{ background: "var(--accent)" }} />2026 Q1</span><span><i style={{ background: "#7a5cf0" }} />Q2</span><span><i style={{ background: "#14a3a3" }} />Q3</span></div>
          {rates.map((p) => <div key={p.name} style={{ marginBottom: 10 }}><div className="muted" style={{ fontSize: 12.5 }}>{p.name}</div>
            {p.qs.map((q, i) => <div key={q.q} className="bar-row" style={{ gridTemplateColumns: "34px 1fr 90px", margin: "2px 0" }}><span className="faint">{q.q.slice(4)}</span><div><div className={`bar ${i === 1 ? "q2" : i === 2 ? "q3" : ""}`} style={{ width: `${q.rate}%` }} /></div><span>{q.rate.toFixed(1)}% <span className="faint">n={q.e}</span></span></div>)}</div>)}
        </div>
        <div className="card" style={{ padding: 16 }}>
          <div className="row wrap"><strong>Enrolment by institution</strong><span className="spacer" />
            <select className="input" style={{ width: 150 }} value={prog} onChange={(e) => setProg(e.target.value)}>{kpi && Object.entries(kpi.programs).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
            <select className="input" style={{ width: 90 }} value={quarter} onChange={(e) => setQuarter(e.target.value)}>{["2026Q1", "2026Q2", "2026Q3"].map((q) => <option key={q}>{q}</option>)}</select></div>
          <div style={{ marginTop: 10 }}>{byInst.length === 0 ? <p className="muted">No institution reported this programme in this quarter.</p> : byInst.map((r) => <div key={r.institution_id} className="bar-row"><span>{kpi?.institutions[r.institution_id]}</span><div><div className="bar" style={{ width: `${(100 * r.enrolled) / maxE}%` }} /></div><span>{r.enrolled}</span></div>)}</div>
        </div>
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <div className="row wrap" style={{ padding: "14px 16px" }}><strong>Commitment ledger</strong><Pill tone={overdueN ? "bad" : "ok"}>{overdueN} overdue as of 31 Oct 2026</Pill><span className="spacer" />
          <div className="seg">{(["all", "overdue", "open", "done", "approved"] as const).map((f) => <button key={f} className={filter === f ? "on" : ""} onClick={() => setFilter(f)}>{f === "approved" ? "from approved minutes" : f}</button>)}</div></div>
        <div style={{ maxHeight: 420, overflow: "auto" }}>
          <table className="tbl"><thead><tr><th>Owner</th><th>Institution</th><th>Commitment</th><th>Due</th><th>Status</th><th>Source</th></tr></thead><tbody>
            {shown.map((e) => <tr key={e.id} className={e.overdue ? "over" : ""}><td>{e.owner}</td><td>{e.institution}</td><td>{e.action}</td>
              <td>{e.due ?? <span className="faint">not stated</span>}{e.original_due && e.due && e.original_due !== e.due && <div className="faint" style={{ fontSize: 11.5 }}>was {e.original_due}</div>}</td>
              <td>{e.overdue ? <Pill tone="bad">overdue</Pill> : <Pill tone={e.status === "done" ? "ok" : undefined}>{e.status}</Pill>}</td>
              <td>{e.source.startsWith("minutes_") ? <button className="btn sm" onClick={() => onOpenDoc(e.source)}>{e.source}</button> : <Pill tone="accent">{e.source}</Pill>}{e.approved_by !== "(seed)" && <div className="faint" style={{ fontSize: 11.5 }}>approved by {e.approved_by.split(":")[0]}</div>}</td></tr>)}
          </tbody></table>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Audit
export function Audit({ refreshKey, toast }: { refreshKey: number; toast: (m: string, bad?: boolean) => void }) {
  const [ev, setEv] = useState<AuditEvent[]>([]);
  const [total, setTotal] = useState(0);
  const [prefix, setPrefix] = useState("");
  const [ver, setVer] = useState<{ ok: boolean; checked: number; reason: string; head: string } | null>(null);
  const [tamper, setTamper] = useState<{ tampered_seq: number; detected: boolean; bad_seq: number | null; reason: string } | null>(null);
  const load = useCallback(() => api.audit().then((r) => { setEv([...r.events].reverse()); setTotal(r.total); }), []);
  useEffect(() => { load(); api.auditVerify().then(setVer); }, [load, refreshKey]);
  const actions = useMemo(() => [...new Set(ev.map((e) => e.action.split(".")[0]))].sort(), [ev]);
  const shown = ev.filter((e) => !prefix || e.action.startsWith(prefix));
  const tone = (a: string) => (a.includes("denied") || a.includes("blocked") || a.includes("abort") ? "bad" : a.startsWith("approval") ? "accent" : a.startsWith("tool") ? undefined : undefined);

  return (
    <div className="page">
      <div className="page-head"><h2>Audit log</h2><p>Append-only and hash-chained: each event contains the hash of the one before it. Raw text is never stored, only hashes of masked text.</p></div>
      <div className="card" style={{ padding: 16, marginBottom: 16 }}>
        <div className="row wrap">
          {ver && <Pill tone={ver.ok ? "ok" : "bad"}>{ver.ok ? `✓ Chain intact · ${ver.checked} events` : `✕ ${ver.reason}`}</Pill>}
          <span className="chain">head {ver?.head.slice(0, 16)}…</span><span className="spacer" />
          <button className="btn" onClick={() => api.auditVerify().then((v) => { setVer(v); toast(v.ok ? "Chain verified." : v.reason, !v.ok); })}>Verify integrity</button>
          <button className="btn" onClick={() => api.tamper().then((t) => { setTamper(t); })}>Simulate tampering</button>
        </div>
        {tamper && <p style={{ margin: "12px 0 0" }}><Pill tone={tamper.detected ? "ok" : "bad"}>{tamper.detected ? "Detected" : "NOT detected"}</Pill> On a <em>copy</em> of the log, event #{tamper.tampered_seq} was edited. Verification fails at event #{tamper.bad_seq}: <span className="muted">{tamper.reason}</span>. The real log was not touched.</p>}
        <p className="faint" style={{ margin: "10px 0 0", fontSize: 12.5 }}>Honest scope: this makes tampering detectable, not impossible. Someone with database access could rewrite the whole chain unless the head hash is kept elsewhere.</p>
      </div>
      <div className="card">
        <div className="row wrap" style={{ padding: "12px 16px" }}><strong>{shown.length} of {total} events</strong><span className="spacer" />
          <div className="seg"><button className={!prefix ? "on" : ""} onClick={() => setPrefix("")}>all</button>{actions.map((a) => <button key={a} className={prefix === a ? "on" : ""} onClick={() => setPrefix(a)}>{a}</button>)}</div></div>
        <div style={{ maxHeight: "60vh", overflow: "auto" }}>
          <table className="tbl"><thead><tr><th>#</th><th>Time</th><th>Actor</th><th>Action</th><th>Detail</th><th>Chain</th></tr></thead><tbody>
            {shown.map((e) => <tr key={e.seq}><td className="mono">{e.seq}</td><td className="mono faint">{e.ts.slice(11, 19)}</td><td>{e.actor.split(":")[0]}</td><td><Pill tone={tone(e.action)}>{e.action}</Pill></td>
              <td className="muted" style={{ maxWidth: 380, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={JSON.stringify(e.payload)}>{e.subject} {Object.entries(e.payload).slice(0, 3).map(([k, v]) => `${k}=${typeof v === "object" ? "…" : String(v).slice(0, 28)}`).join(" ")}</td>
              <td className="chain">{e.prev_hash.slice(0, 6)} → {e.hash.slice(0, 6)}</td></tr>)}
          </tbody></table>
        </div>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------ Lab: compare configurations on one question
const CFG = [
  { k: "C0", t: "No documents", d: "One model call, question only. The simplest baseline." },
  { k: "C0b", t: "Whole corpus in the prompt", d: "Long-context baseline: every network document pasted in." },
  { k: "C1", t: "Retrieve then answer", d: "Fixed workflow: hybrid search, one answer call." },
  { k: "C2", t: "Agent with tools", d: "Plan, search, read, query data, answer." },
  { k: "C3", t: "Agent + verifier", d: "C2, then claim checking and one revision if contradicted." },
];
export function Lab({ persona, tasks }: { persona: string; tasks: TaskMeta[] }) {
  const [q, setQ] = useState("");
  const [cfgs, setCfgs] = useState<string[]>(["C0b", "C1", "C2", "C3"]);
  const [res, setRes] = useState<CompareResult[]>([]);
  const [gold, setGold] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { if (!q && tasks.length) setQ(tasks[0].question); }, [tasks, q]);
  const run = async () => {
    setBusy(true); setRes([]); setErr(null);
    try {
      await stream("/api/compare", { persona, question: q, configs: cfgs }, (e) => {
        if (e.type === "start") setGold(Boolean(e.gold));
        if (e.type === "result") setRes((r) => [...r, e as unknown as CompareResult]);
        if (e.type === "error") setErr(String(e.message));
      });
    } catch (e) { setErr((e as Error).message); } finally { setBusy(false); }
  };
  const maxCost = Math.max(1e-9, ...res.map((r) => r.cost_usd));
  return (
    <div className="page">
      <div className="page-head"><h2>Lab</h2><p>Run the same question through different system designs and see accuracy, cost and time side by side. This is the thesis experiment, one question at a time.</p></div>
      <div className="card" style={{ padding: 16 }}>
        <div className="row wrap" style={{ marginBottom: 10 }}>
          <select className="input" style={{ flex: 1, minWidth: 260 }} value={tasks.some((t) => t.question === q) ? q : ""} onChange={(e) => e.target.value && setQ(e.target.value)}>
            <option value="">Custom question…</option>{tasks.map((t) => <option key={t.id} value={t.question}>[{t.type}, {t.lang}] {t.question.slice(0, 110)}</option>)}</select>
        </div>
        <textarea className="input" rows={2} value={q} onChange={(e) => setQ(e.target.value)} />
        <div className="row wrap" style={{ marginTop: 10 }}>
          {CFG.map((c) => <label key={c.k} className="row" style={{ gap: 6, padding: "4px 10px", border: "1px solid var(--border)", borderRadius: 8 }} title={c.d}>
            <input type="checkbox" checked={cfgs.includes(c.k)} onChange={(e) => setCfgs(e.target.checked ? [...cfgs, c.k] : cfgs.filter((x) => x !== c.k))} /><strong>{c.k}</strong><span className="muted">{c.t}</span></label>)}
          <span className="spacer" /><button className="btn primary" disabled={busy || !q.trim() || !cfgs.length} onClick={run}>{busy ? <span className="spinner" /> : "Run comparison"}</button>
        </div>
      </div>
      {err && <p><Pill tone="bad">{err}</Pill></p>}
      {res.length > 0 && <>
        <p className="muted" style={{ margin: "14px 0 6px" }}>{gold ? "This question has a known answer (derived from the scenario facts, not from a model), so each result is scored." : "Custom question: no gold answer, results are not scored."}</p>
        <div className="grid2">
          {res.map((r) => (
            <div key={r.config} className="card" style={{ padding: 14 }}>
              <div className="row wrap"><strong>{r.config}</strong><span className="muted">{CFG.find((c) => c.k === r.config)?.t}</span><span className="spacer" />
                {r.score && <Pill tone={r.score.success ? "ok" : "bad"}>{r.score.success ? "✓ correct" : `✕ recall ${(r.score.recall * 100).toFixed(0)}%`}</Pill>}
                {r.error && <Pill tone="bad">error</Pill>}</div>
              <p style={{ margin: "10px 0", whiteSpace: "pre-wrap" }}>{r.error ?? (r.answer || "(no answer)")}</p>
              <div className="bar-row" style={{ gridTemplateColumns: "50px 1fr 70px" }}><span className="faint">cost</span><div><div className="bar" style={{ width: `${(100 * r.cost_usd) / maxCost}%` }} /></div><span>{money(r.cost_usd)}</span></div>
              <div className="row wrap muted" style={{ fontSize: 12.5 }}><span>{r.latency_s}s</span><span>·</span><span>{r.calls} model calls</span>{r.meta.steps != null && <><span>·</span><span>{String(r.meta.steps)} tool steps</span></>}{r.meta.revised === true && <Pill tone="warn">revised after verifier</Pill>}{r.citations.length > 0 && <><span>·</span><span>cites {r.citations.join(", ")}</span></>}</div>
            </div>))}
        </div>
      </>}
    </div>
  );
}
