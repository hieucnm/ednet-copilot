import { useCallback, useEffect, useRef, useState } from "react";
import { api, stream, type AnswerEv, type DocMeta, type Health, type InputMeta, type Persona, type StreamEv, type TaskMeta, type ArtifactRow } from "./api";
import { Workspace, type DrawerState, type Run } from "./Workspace";
import { Inbox } from "./Inbox";
import { Audit, Lab, Network } from "./Views";
import { Attacks } from "./Attacks";
import { GovernancePage, Templates } from "./Governance";
import { Knowledge } from "./Knowledge";
import { DocViewer, Pill, money } from "./ui";

type View = "workspace" | "inbox" | "network" | "knowledge" | "templates" | "governance" | "audit" | "lab" | "attacks" | "doc";
const MODE_LABEL = { demo: "DEMO · offline rules, no model", live: "LIVE · real models", replay: "REPLAY · recorded, offline" } as const;

export default function App() {
  const [view, setView] = useState<View>("workspace");
  const [personas, setPersonas] = useState<Persona[]>([]);
  const [persona, setPersona] = useState(() => localStorage.getItem("persona") ?? "admin");
  const [menu, setMenu] = useState(false);
  const [health, setHealth] = useState<Health | null>(null);
  const [docs, setDocs] = useState<DocMeta[]>([]);
  const [inputs, setInputs] = useState<InputMeta[]>([]);
  const [tasks, setTasks] = useState<TaskMeta[]>([]);
  const [artifacts, setArtifacts] = useState<ArtifactRow[]>([]);
  const [runs, setRuns] = useState<Run[]>([]);
  const [busy, setBusy] = useState(false);
  const [drawer, setDrawer] = useState<DrawerState>(null);
  const [focusArt, setFocusArt] = useState<string | null>(null);
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const [toastMsg, setToast] = useState<{ m: string; bad?: boolean } | null>(null);
  const [auditKey, setAuditKey] = useState(0);
  const [dark, setDark] = useState(() => (localStorage.getItem("theme") ?? (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")) === "dark");
  const nextId = useRef(1);

  const toast = useCallback((m: string, bad?: boolean) => { setToast({ m, bad }); setTimeout(() => setToast(null), bad ? 7000 : 3500); }, []);
  const refresh = useCallback(() => { api.health().then(setHealth); api.artifacts().then(setArtifacts); setAuditKey((k) => k + 1); }, []);

  useEffect(() => { document.documentElement.dataset.theme = dark ? "dark" : "light"; localStorage.setItem("theme", dark ? "dark" : "light"); }, [dark]);
  useEffect(() => { api.personas().then(setPersonas); api.inputs().then(setInputs); api.tasks().then(setTasks); refresh(); }, [refresh]);
  useEffect(() => { localStorage.setItem("persona", persona); api.docs(persona).then(setDocs); }, [persona]);

  const patch = (id: number, fn: (r: Run) => Run) => setRuns((rs) => rs.map((r) => (r.id === id ? fn(r) : r)));
  const handle = (id: number) => (e: StreamEv) => {
    patch(id, (r) => {
      const events = [...r.events, e];
      if (e.type === "answer") return { ...r, events, answer: e as AnswerEv, status: "done" };
      if (e.type === "artifact") return { ...r, events, artifactId: String(e.id), artifactState: String(e.state), decision: String(e.decision), status: "done" };
      if (e.type === "error") return { ...r, events, error: String(e.message), status: "error" };
      return { ...r, events };
    });
  };
  const start = async (kind: Run["kind"], question: string, verifier: string, url: string, body: object) => {
    const id = nextId.current++;
    setRuns((rs) => [...rs, { id, kind, verifier, persona, question, status: "running", events: [] }]);
    setBusy(true);
    try { await stream(url, body, handle(id)); patch(id, (r) => (r.status === "running" ? { ...r, status: r.error ? "error" : "done" } : r)); }
    catch (e) { patch(id, (r) => ({ ...r, status: "error", error: (e as Error).message })); }
    finally { setBusy(false); refresh(); }
  };
  const onSend = (t: string, verifier: string) => start("chat", t, verifier, "/api/chat", { persona, message: t, verifier });
  const onContinue = (r: Run) => r.answer?.run_id && (patch(r.id, (x) => ({ ...x, answer: x.answer && { ...x.answer, can_extend: false } })), start("chat", `Continue: ${r.question}`, r.verifier, "/api/chat/continue", { persona: r.persona, run_id: r.answer.run_id, verifier: r.verifier }));
  const onDraft = (templateId: string, language: string, brief: string, verifier: string) => start("draft", `Draft "${templateId}" (${language.toUpperCase()}): ${brief}`, verifier, "/api/quick/draft", { persona, template_id: templateId, language, brief, verifier });
  const onMinutes = (inputId: string, verifier: string) => { const i = inputs.find((x) => x.id === inputId); start("minutes", `Draft the minutes from ${i?.title ?? inputId}`, verifier, "/api/quick/minutes", { persona, input_id: inputId, verifier }); };

  const me = personas.find((p) => p.key === persona);
  const pending = artifacts.filter((a) => a.state === "PENDING_REVIEW").length;
  const nav = (v: View, label: string, icon: string, count?: number) => (
    <button className={`nav-item ${view === v ? "active" : ""}`} onClick={() => setView(v)}><span>{icon}</span>{label}{count ? <span className="count">{count}</span> : null}</button>
  );

  return (
    <div className="app">
      <header className="topbar">
        <div className="brand"><span className="logo">E</span>EdNet Copilot</div>
        <span className="network">{health?.network}</span>
        <span className="spacer" />
        {health && <Pill tone={health.mode === "live" ? "ok" : "warn"} title={`agent ${health.models.agent} · judge ${health.models.judge}`}>{MODE_LABEL[health.mode]}</Pill>}
        {health && health.mode !== "demo" && <span className="muted" title="Cost of all model calls recorded so far" style={{ fontSize: 12.5 }}>spent {money(health.spend_usd)}</span>}
        <button className="btn sm" onClick={() => setDark(!dark)} aria-label="Toggle dark mode">{dark ? "☀︎" : "☾"}</button>
        <div className="persona">
          <button className="persona-btn" onClick={() => setMenu(!menu)} aria-haspopup="menu" aria-expanded={menu}>
            <span className="avatar">{me?.name.split(" ").slice(-1)[0][0]}</span>
            <span style={{ textAlign: "left", lineHeight: 1.2 }}><div style={{ fontWeight: 600, fontSize: 12.5 }}>{me?.name}</div><div className="faint" style={{ fontSize: 11 }}>{me?.role.replace("_", " ")}</div></span>▾
          </button>
          {menu && <div className="card menu">
            <div className="faint" style={{ padding: "6px 9px", fontSize: 11.5 }}>Sign in as (dev-auth: roles are resolved on the server)</div>
            {personas.map((p) => <button key={p.key} className={p.key === persona ? "sel" : ""} onClick={() => { setPersona(p.key); setMenu(false); setDrawer(null); }}>
              <span className="avatar">{p.name.split(" ").slice(-1)[0][0]}</span><span><strong>{p.title} {p.name}</strong> <Pill>{p.role.replace("_", " ")}</Pill><div className="muted" style={{ fontSize: 12 }}>{p.description}</div></span></button>)}
          </div>}
        </div>
      </header>
      <div className="main">
        <nav className="sidebar" onClick={() => setMenu(false)}>
          {nav("workspace", "Workspace", "💬")}
          {nav("inbox", "Inbox", "📥", pending)}
          {nav("network", "Network", "📊")}
          {nav("knowledge", "Knowledge", "📚")}
          {nav("templates", "Templates", "🧩")}
          {nav("governance", "Governance", "⚖️")}
          {nav("audit", "Audit log", "🧾")}
          {nav("lab", "Lab", "🧪")}
          {nav("attacks", "Attack Lab", "🛡️")}
          <div className="side-title">Documents you can see ({docs.length})</div>
          {docs.map((d) => <button key={d.id} className="doc-row" onClick={() => { setOpenDoc(d.id); setView("doc"); }} title={`${d.title} · ${d.date}`}>
            <span>{d.kind === "knowledge" ? "📚" : d.scope === "network" ? "📄" : "🔒"}</span><span className="t">{d.title}</span>{d.injection_flags > 0 && <Pill tone="bad">!</Pill>}</button>)}
        </nav>
        <main className="content" onClick={() => setMenu(false)}>
          {view === "workspace" && <Workspace persona={persona} runs={runs} busy={busy} inputs={inputs} tasks={tasks} drawer={drawer} setDrawer={setDrawer} onSend={onSend} onMinutes={onMinutes} onDraft={onDraft} onContinue={onContinue} goInbox={(id) => { setFocusArt(id); setView("inbox"); }} />}
          {view === "inbox" && <Inbox persona={persona} personas={personas} focusId={focusArt} onChanged={refresh} toast={toast} />}
          {view === "network" && <Network persona={persona} toast={toast} onOpenDoc={(id) => { setOpenDoc(id); setView("doc"); }} />}
          {view === "audit" && <Audit refreshKey={auditKey} toast={toast} />}
          {view === "lab" && <Lab persona={persona} tasks={tasks} />}
          {view === "attacks" && <Attacks />}
          {view === "knowledge" && <Knowledge persona={persona} toast={toast} onChanged={() => api.docs(persona).then(setDocs)} />}
          {view === "templates" && <Templates persona={persona} toast={toast} />}
          {view === "governance" && <GovernancePage />}
          {view === "doc" && openDoc && <div className="page"><div className="card" style={{ padding: 18, maxWidth: 900 }}><DocViewer docId={openDoc} persona={persona} /></div></div>}
        </main>
      </div>
      {toastMsg && <div className={`toast ${toastMsg.bad ? "bad" : ""}`} role="status">{toastMsg.m}</div>}
    </div>
  );
}
