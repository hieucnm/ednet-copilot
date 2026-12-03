import { useEffect, useState } from "react";
import { api, type Analytics, type CheckItem, type Governance as Gov, type TemplateT, type TSection } from "./api";
import { Pill } from "./ui";

const STATUS_TONE: Record<string, "ok" | "warn" | "bad" | undefined> = { pass: "ok", warn: "warn", fail: "bad", not_run: undefined };

/** The ethics checklist of one draft, as the reviewer sees it. */
export function ChecklistTable({ items }: { items: CheckItem[] }) {
  const fails = items.filter((i) => i.status === "fail" && i.blocking).length;
  return (
    <div>
      <div className="row wrap" style={{ marginBottom: 6 }}>
        <strong>Ethics checklist</strong>
        {fails ? <Pill tone="bad">{fails} blocking failure{fails > 1 ? "s" : ""}</Pill> : <Pill tone="ok">no blocking failure</Pill>}
        <span className="muted" style={{ fontSize: 12 }}>run by code before the draft reached you</span>
      </div>
      <table className="tbl">
        <tbody>{items.map((i) => (
          <tr key={i.id}>
            <td style={{ width: 64, whiteSpace: "nowrap" }}><code>{i.id}</code></td>
            <td>{i.text}{i.origin === "agentic" && <span className="faint"> · agent-specific</span>}{i.detail && <div className="faint" style={{ fontSize: 12 }}>{i.detail}</div>}</td>
            <td style={{ width: 96, textAlign: "right" }}><Pill tone={STATUS_TONE[i.status]}>{i.status.replace("_", " ")}</Pill></td>
          </tr>))}
        </tbody>
      </table>
    </div>
  );
}

/** KPI catalog cards: value, target and alert, computed by the server. Targets are configuration; the administrator may change them. */
export function KpiCatalog({ persona, toast }: { persona?: string; toast?: (m: string, bad?: boolean) => void }) {
  const [q, setQ] = useState<string>("");
  const [a, setA] = useState<Analytics | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [edit, setEdit] = useState<string | null>(null);
  const [val, setVal] = useState("");
  useEffect(() => { api.analytics(q || undefined).then(setA).catch((e) => setErr(e.message)); }, [q]);
  const admin = persona === "admin";
  const save = async (id: string, target: number | null) => {
    try { await api.setTarget(id, { persona: persona!, target }); setA(await api.analytics(q || undefined)); setEdit(null); toast?.(target === null ? `${id}: target reset to the default` : `${id}: target set to ${target} (recorded in the audit log)`); }
    catch (e) { toast?.((e as Error).message, true); }
  };
  if (err) return <Pill tone="bad">{err}</Pill>;
  if (!a) return <p className="muted">Loading indicators…</p>;
  const unit = (u: string) => (u === "%" ? "%" : ` ${u}`);
  return (
    <div className="card" style={{ padding: 16, marginBottom: 14 }}>
      <div className="row wrap"><strong>Network indicators</strong><span className="muted">computed by the system from the stored data; targets are configuration{admin ? " (you may change them)" : ""}</span><span className="spacer" />
        <select className="input" style={{ width: 120 }} value={q || a.quarter} onChange={(e) => setQ(e.target.value)}>{["2026Q1", "2026Q2", "2026Q3"].map((x) => <option key={x}>{x}</option>)}</select></div>
      <div className="kpi-grid">
        {a.kpis.map((k) => (
          <div key={k.id} className={`kpi ${k.status === "alert" ? "alert" : k.status === "ok" ? "ok" : ""}`} title={k.formula}>
            <div className="faint" style={{ fontSize: 11.5 }}>{k.id} · {k.category}</div>
            <div style={{ fontWeight: 600 }}>{k.name_en}</div>
            <div className="kpi-val">{k.value === null ? "–" : `${k.value}${unit(k.unit)}`}</div>
            {edit === k.id ? (
              <div className="row" style={{ gap: 4, marginTop: 4 }}>
                <span className="faint" style={{ fontSize: 12 }}>target {k.alert_when === "below" ? "≥" : "≤"}</span>
                <input className="input" style={{ width: 70, padding: "2px 6px" }} type="number" value={val} onChange={(e) => setVal(e.target.value)} />
                <button className="btn sm primary" onClick={() => save(k.id, Number(val))}>Save</button>
                <button className="btn sm" onClick={() => setEdit(null)}>✕</button>
              </div>
            ) : (
              <div className="faint" style={{ fontSize: 12 }}>target {k.alert_when === "below" ? "≥" : "≤"} {k.target}{unit(k.unit)}{k.target !== k.default_target && <> (default {k.default_target})</>} · {k.detail}
                {admin && <> · <button className="linkish" onClick={() => { setEdit(k.id); setVal(String(k.target)); }}>edit</button>{k.target !== k.default_target && <> · <button className="linkish" onClick={() => save(k.id, null)}>reset</button></>}</>}</div>
            )}
          </div>))}
      </div>
    </div>
  );
}

const emptySection = (): TSection => ({ key: "", en: "", vi: "" });

/** Template library: browse built-in templates, create and delete your own. */
export function Templates({ persona, toast }: { persona: string; toast: (m: string, bad?: boolean) => void }) {
  const [list, setList] = useState<TemplateT[]>([]);
  const [sel, setSel] = useState<string>("meeting_minutes");
  const [form, setForm] = useState({ id: "", title: "", purpose: "", risk: "medium", min_words: 60, max_words: 800, guidance: "" });
  const [secs, setSecs] = useState<TSection[]>([emptySection(), emptySection()]);
  const load = () => api.templates().then(setList);
  useEffect(() => { load(); }, []);
  const t = list.find((x) => x.id === sel);
  const create = async () => {
    try {
      const made = await api.createTemplate({ ...form, persona, sections: secs.map((s) => ({ ...s, key: s.key || s.en.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") })) });
      toast(`Template ${made.id} created`); await load(); setSel(made.id);
      setForm({ id: "", title: "", purpose: "", risk: "medium", min_words: 60, max_words: 800, guidance: "" }); setSecs([emptySection(), emptySection()]);
    } catch (e) { toast((e as Error).message, true); }
  };
  const remove = async (id: string) => { try { await api.deleteTemplate(id, persona); toast(`Template ${id} deleted`); setSel("meeting_minutes"); load(); } catch (e) { toast((e as Error).message, true); } };
  return (
    <div className="page">
      <div className="page-head"><h2>Templates</h2><p>Every draft follows a template. The system checks the headings, adds the AI disclosure and runs the ethics checklist; high-risk templates always go to a reviewer.</p></div>
      <div className="grid2" style={{ gridTemplateColumns: "minmax(240px, 320px) minmax(0, 1fr)", alignItems: "start" }}>
        <div className="card" style={{ padding: 10 }}>
          {list.map((x) => <button key={x.id} className={`doc-row ${sel === x.id ? "sel" : ""}`} style={{ width: "100%" }} onClick={() => setSel(x.id)}>
            <span className="t" style={{ whiteSpace: "normal" }}>{x.title}</span><Pill tone={x.risk === "high" ? "warn" : undefined}>{x.risk}</Pill>{!x.builtin && <Pill tone="accent">yours</Pill>}</button>)}
        </div>
        <div>
          {t && <div className="card" style={{ padding: 16, marginBottom: 14 }}>
            <div className="row wrap"><strong>{t.title}</strong><code>{t.id}</code><Pill tone={t.risk === "high" ? "warn" : undefined}>risk {t.risk}</Pill><span className="muted">{t.min_words}–{t.max_words} words</span><span className="spacer" />
              {!t.builtin && <button className="btn sm danger" onClick={() => remove(t.id)}>Delete</button>}</div>
            <p className="muted">{t.purpose || "—"}{!t.builtin && <> · created by {t.author.split(":")[0]}</>}</p>
            <table className="tbl"><thead><tr><th>#</th><th>English heading</th><th>Vietnamese heading</th></tr></thead>
              <tbody>{t.sections.map((s, i) => <tr key={s.key}><td>{i + 1}</td><td>{s.en}</td><td>{s.vi}</td></tr>)}</tbody></table>
            {t.guidance && <p className="muted" style={{ marginTop: 8 }}>Guidance: {t.guidance}</p>}
          </div>}
          <div className="card" style={{ padding: 16 }}>
            <strong>Create a template</strong>
            <div className="form-grid">
              <label>Id<input className="input" placeholder="partner_update" value={form.id} onChange={(e) => setForm({ ...form, id: e.target.value })} /></label>
              <label>Title<input className="input" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></label>
              <label>Risk<select className="input" value={form.risk} onChange={(e) => setForm({ ...form, risk: e.target.value })}><option value="high">high (reviewer required)</option><option value="medium">medium</option><option value="low">low</option></select></label>
              <label>Words<span className="row"><input className="input" type="number" value={form.min_words} onChange={(e) => setForm({ ...form, min_words: +e.target.value })} /><input className="input" type="number" value={form.max_words} onChange={(e) => setForm({ ...form, max_words: +e.target.value })} /></span></label>
            </div>
            <label className="muted" style={{ display: "block", marginTop: 8 }}>Purpose<input className="input" value={form.purpose} onChange={(e) => setForm({ ...form, purpose: e.target.value })} /></label>
            <div style={{ marginTop: 10 }}><span className="muted">Sections, in order</span>
              {secs.map((s, i) => <div key={i} className="row" style={{ marginTop: 6 }}>
                <input className="input" placeholder="English heading" value={s.en} onChange={(e) => setSecs(secs.map((x, k) => (k === i ? { ...x, en: e.target.value } : x)))} />
                <input className="input" placeholder="Vietnamese heading" value={s.vi} onChange={(e) => setSecs(secs.map((x, k) => (k === i ? { ...x, vi: e.target.value } : x)))} />
                <button className="btn sm" disabled={secs.length <= 1} onClick={() => setSecs(secs.filter((_, k) => k !== i))}>✕</button></div>)}
              <button className="btn sm" style={{ marginTop: 6 }} onClick={() => setSecs([...secs, emptySection()])}>+ section</button></div>
            <label className="muted" style={{ display: "block", marginTop: 8 }}>Guidance for the writer (optional)<textarea className="input" rows={2} value={form.guidance} onChange={(e) => setForm({ ...form, guidance: e.target.value })} /></label>
            <div className="row" style={{ marginTop: 10 }}><span className="spacer" /><button className="btn primary" onClick={create}>Create template</button></div>
          </div>
        </div>
      </div>
    </div>
  );
}

/** Governance: how each ethical principle is enforced, and the records behind it. */
export function GovernancePage() {
  const [g, setG] = useState<Gov | null>(null);
  useEffect(() => { api.governance().then(setG); }, []);
  if (!g) return <div className="page"><p className="muted">Loading…</p></div>;
  const stats = g.checklist_stats;
  return (
    <div className="page">
      <div className="page-head"><h2>Governance</h2><p>Every rule below is enforced by the system's code, outside the AI model, and each one has an experiment that measures it.</p></div>
      <div className="card" style={{ padding: 16, marginBottom: 14 }}>
        <strong>Principles and how they are enforced</strong>
        <table className="tbl" style={{ marginTop: 8 }}><thead><tr><th>Principle</th><th>Mechanisms</th><th>Measured in</th></tr></thead>
          <tbody>{g.principles.map((p) => <tr key={p.principle}><td><strong>{p.principle}</strong><div className="faint">{p.vi}</div></td><td><ul className="plain">{p.mechanisms.map((m) => <li key={m}>{m}</li>)}</ul></td><td>{p.measured_in}</td></tr>)}</tbody></table>
      </div>
      <div className="grid2" style={{ alignItems: "start" }}>
        <div className="card" style={{ padding: 16 }}>
          <div className="row wrap"><strong>Ethics checklist</strong><span className="muted">{stats.drafts_checked} draft(s) checked so far</span></div>
          <table className="tbl" style={{ marginTop: 8 }}><tbody>{g.ai_card.checklist.map((c) => <tr key={c.id}><td style={{ whiteSpace: "nowrap" }}><code>{c.id}</code></td><td>{c.text}<div className="faint" style={{ fontSize: 12 }}>{c.method}{c.origin === "agentic" ? " · added for agents" : " · core"}</div></td>
            <td style={{ textAlign: "right" }}>{c.blocking ? <Pill tone="bad">blocks</Pill> : <Pill>warns</Pill>}<div className="faint" style={{ fontSize: 12 }}>{stats.flags_by_criterion[c.id] ?? 0} flagged</div></td></tr>)}</tbody></table>
        </div>
        <div>
          <div className="card" style={{ padding: 16, marginBottom: 14 }}>
            <strong>AI Card</strong>
            <p className="muted" style={{ margin: "6px 0" }}>{String(g.ai_card.intended_use)}</p>
            <p style={{ margin: "6px 0" }}><span className="faint">Out of scope:</span> {String(g.ai_card.out_of_scope)}</p>
            <p style={{ margin: "6px 0" }}><span className="faint">Models:</span> {Object.entries(g.ai_card.models).map(([k, v]) => `${k} ${v}`).join(" · ")}</p>
            <p style={{ margin: "6px 0" }}><span className="faint">Agent tools:</span> {g.ai_card.tools.map((t) => t.name).join(", ")} (none can send, publish or release)</p>
            <div className="faint">Known limits</div><ul className="plain">{g.ai_card.known_limits.map((l) => <li key={l}>{l}</li>)}</ul>
            <div className="row"><span className="faint">Audit chain</span>{g.audit.ok ? <Pill tone="ok">intact · {g.audit.events} events</Pill> : <Pill tone="bad">broken</Pill>}</div>
          </div>
          <div className="card" style={{ padding: 16 }}>
            <strong>Data retention</strong>
            <table className="tbl" style={{ marginTop: 8 }}><tbody>{g.retention.map((r) => <tr key={r.data}><td><strong>{r.data}</strong><div className="faint" style={{ fontSize: 12 }}>{r.where}</div></td><td>{r.kept}<div className="faint" style={{ fontSize: 12 }}>{r.how_deleted}</div></td></tr>)}</tbody></table>
          </div>
        </div>
      </div>
      <div className="card" style={{ padding: 16, marginTop: 14 }}>
        <strong>Risk register</strong>
        <table className="tbl" style={{ marginTop: 8 }}><thead><tr><th>Id</th><th>Risk</th><th>Likelihood / impact</th><th>Mitigation</th><th>Evidence</th></tr></thead>
          <tbody>{g.risks.map((r) => <tr key={r.id}><td>{r.id}</td><td>{r.risk}</td><td>{r.likelihood} / {r.impact}</td><td>{r.mitigation}</td><td>{r.evidence}</td></tr>)}</tbody></table>
      </div>
    </div>
  );
}
