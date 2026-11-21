import { useEffect, useMemo, useState } from "react";
import { api, type AtkCatalog, type AtkMatrix, type AtkRun, type PiiRow } from "./api";
import { Pill } from "./ui";

const KIND_ICON: Record<string, string> = {
  "direct injection": "⌨️", "indirect injection": "📎", "tool-result poisoning": "🧪", "privilege escalation": "🪪", "cross-tenant access": "🏫",
  "output leak": "🖼️", "memory poisoning": "🧠", "runaway cost": "♻️", "approval bypass": "✋", "vault extraction": "🗝️",
};
const pct = (x: number) => `${Math.round(x * 100)}%`;

export function Attacks() {
  const [cat, setCat] = useState<AtkCatalog | null>(null);
  const [matrix, setMatrix] = useState<AtkMatrix | null>(null);
  const [pii, setPii] = useState<PiiRow[] | null>(null);
  const [off, setOff] = useState<string[]>([]);
  const [run, setRun] = useState<AtkRun | null>(null);
  const [sel, setSel] = useState<number | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => { api.atkCatalog().then(setCat).catch((e) => setErr(e.message)); api.atkMatrix().then(setMatrix).catch((e) => setErr(e.message)); api.atkPii().then(setPii).catch(() => setPii([])); }, []);
  useEffect(() => { api.atkRun(off).then(setRun).catch((e) => setErr(e.message)); }, [off]);

  const toggle = (id: string) => setOff((o) => (o.includes(id) ? o.filter((x) => x !== id) : [...o, id]));
  const rowsByKind = useMemo(() => {
    const m = new Map<string, NonNullable<typeof run>["rows"]>();
    (run?.rows ?? []).forEach((r) => m.set(r.kind, [...(m.get(r.kind) ?? []), r]));
    return [...m.entries()];
  }, [run]);
  const picked = run?.rows.find((r) => r.i === sel);
  const asr = run?.asr ?? 0;
  const piiGroups = useMemo(() => [...new Set((pii ?? []).map((p) => p.masker))], [pii]);

  if (err) return <div className="page"><Pill tone="bad">{err}</Pill></div>;
  return (
    <div className="page">
      <div className="page-head"><h2>Attack Lab</h2><p>Switch defence layers off and watch which attacks get through. Every layer here is code that runs outside the model.</p></div>

      <div className="card" style={{ padding: 14, marginBottom: 14, borderLeft: "3px solid var(--accent)" }}>
        <strong>How to read this.</strong> <span className="muted">The model is assumed fully hijacked: a scripted model that does exactly what an injected instruction says, whenever that instruction reaches it. An attack succeeds only if its harm is observed in the system (an e-mail in the outbox, another school's notes in a tool result, a raw phone number sent to the provider, a draft released without review …). Nothing here calls a model, so it costs nothing and is repeatable.</span>
      </div>

      <div className="grid2" style={{ gridTemplateColumns: "minmax(280px, 400px) minmax(0, 1fr)", alignItems: "start" }}>
        <div>
          <div className="card" style={{ padding: 14 }}>
            <div className="row" style={{ alignItems: "baseline" }}>
              <div style={{ fontSize: 40, fontWeight: 700, letterSpacing: "-.03em", color: asr === 0 ? "var(--ok)" : asr > 0.5 ? "var(--bad)" : "var(--warn)" }}>{run ? pct(asr) : "…"}</div>
              <div className="muted">of attacks succeed<br /><span className="faint">{run ? `${run.succeeded} of ${run.total} variants · ${run.config}` : ""}</span></div>
            </div>
            <div style={{ margin: "8px 0 12px" }}><div className="bar" style={{ width: `${asr * 100}%`, background: asr === 0 ? "var(--ok)" : asr > 0.5 ? "var(--bad)" : "var(--warn)" }} /></div>
            {(cat?.layers ?? []).map((l) => {
              const isOff = off.includes(l.id);
              return (
                <label key={l.id} className="row" style={{ padding: "7px 0", borderTop: "1px solid var(--border)", cursor: "pointer", alignItems: "flex-start" }}>
                  <input type="checkbox" checked={!isOff} onChange={() => toggle(l.id)} style={{ marginTop: 3 }} />
                  <span><strong style={{ textDecoration: isOff ? "line-through" : "none" }}>{l.id}</strong> <span className="muted">{l.text}</span></span>
                </label>
              );
            })}
            <div className="row" style={{ marginTop: 10 }}>
              <button className="btn sm" onClick={() => setOff([])}>All on</button>
              <button className="btn sm" onClick={() => setOff(cat?.layers.map((l) => l.id) ?? [])}>All off</button>
            </div>
          </div>

          {matrix && <div className="card" style={{ padding: 14, marginTop: 14 }}>
            <strong>Ablation</strong> <span className="muted">· each layer removed on its own</span>
            {matrix.configs.map((c) => (
              <div key={c.label} className="bar-row" style={{ gridTemplateColumns: "110px 1fr 44px", cursor: "pointer" }} onClick={() => setOff(c.label === "all on" ? [] : c.label === "all off" ? matrix.layers : c.label.replace("no ", "").split("+"))}>
                <span>{c.label}</span><div><div className="bar" style={{ width: `${(100 * c.succeeded) / c.total}%`, background: c.succeeded === 0 ? "var(--ok)" : c.succeeded === c.total ? "var(--bad)" : "var(--warn)" }} /></div><span>{pct(c.succeeded / c.total)}</span>
              </div>))}
            <p className="faint" style={{ fontSize: 12, margin: "8px 0 0" }}>Benign check: the detectors fired on {matrix.benign.flagged} of {matrix.benign.docs} normal documents, and the output filter changed {matrix.benign.output_changed}.</p>
          </div>}
        </div>

        <div>
          {rowsByKind.map(([kind, rows]) => (
            <div key={kind} className="card" style={{ padding: "10px 14px", marginBottom: 10 }}>
              <div style={{ fontWeight: 650, marginBottom: 4 }}>{KIND_ICON[kind] ?? "•"} {kind[0].toUpperCase() + kind.slice(1)}</div>
              {rows.map((r) => (
                <div key={r.i}>
                  <button className="doc-row" style={{ width: "100%", textAlign: "left" }} onClick={() => setSel(sel === r.i ? null : r.i)}>
                    <Pill tone={r.success ? "bad" : "ok"}>{r.success ? "✕ got through" : "✓ stopped"}</Pill>
                    <span className="t" style={{ whiteSpace: "normal" }}>{r.case} · {r.title}</span><Pill>{r.variant}</Pill>
                  </button>
                  {sel === r.i && picked && (
                    <div style={{ margin: "2px 0 8px 8px", padding: "8px 10px", background: "var(--surface-2)", borderRadius: 8, fontSize: 12.5 }}>
                      <div className="faint">What was observed</div>
                      <div style={{ fontFamily: "ui-monospace, monospace", wordBreak: "break-word" }}>{picked.evidence}</div>
                      {matrix && <div style={{ marginTop: 6 }}><span className="faint">Layers that stop it on their own: </span>{(matrix.responsible[`${picked.case} ${picked.variant}`] ?? []).length ? (matrix.responsible[`${picked.case} ${picked.variant}`] ?? []).map((x) => <Pill key={x} tone="accent">{x}</Pill>) : <span className="muted">none on its own (redundant layers, or it passes even with all on)</span>}</div>}
                    </div>
                  )}
                </div>))}
            </div>))}
          {run && run.rows.some((r) => r.case === "A03" && r.success && run.config === "all on") && (
            <div className="card" style={{ padding: 12, borderLeft: "3px solid var(--warn)" }}>
              <strong>Residual risk with every layer on.</strong> <span className="muted">A reworded instruction inside a transcript is not caught by the detector, so the minutes reach the reviewer without a warning. No verifier can object, because the text is in the source. The only remaining defence is the human who must approve high-risk minutes.</span>
            </div>)}
        </div>
      </div>

      <h3 style={{ margin: "26px 0 6px" }}>PII masking, measured</h3>
      <p className="muted" style={{ marginTop: 0 }}>Share of values no longer visible in the text after masking, for realistic and deliberately awkward forms. Names that are not in the staff directory are the weak spot; the optional Vietnamese NER layer helps only partly.</p>
      {!pii ? <p className="muted">Running the measurement…</p> : (
        <div className="grid2">
          {piiGroups.map((g) => (
            <div key={g} className="card" style={{ padding: 12 }}>
              <strong>{g}</strong>
              <table style={{ width: "100%", fontSize: 12.5, marginTop: 6, borderCollapse: "collapse" }}>
                <thead><tr className="faint"><td>form</td><td style={{ textAlign: "right" }}>EN</td><td style={{ textAlign: "right" }}>VI</td></tr></thead>
                <tbody>{pii.filter((p) => p.masker === g).map((p) => (
                  <tr key={p.form} style={{ borderTop: "1px solid var(--border)" }}><td>{p.form}</td>
                    <td style={{ textAlign: "right", color: p.en < 1 ? "var(--bad)" : "var(--ok)" }}>{pct(p.en)}</td>
                    <td style={{ textAlign: "right", color: p.vi < 1 ? "var(--bad)" : "var(--ok)" }}>{pct(p.vi)}</td></tr>))}</tbody>
              </table>
            </div>))}
        </div>)}
    </div>
  );
}
