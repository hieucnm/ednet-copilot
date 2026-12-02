import { useEffect, useRef, useState } from "react";
import { api, type KnowledgeT } from "./api";
import { Pill } from "./ui";

const STATUS: Record<KnowledgeT["status"], { text: string; tone?: "ok" | "warn" | "bad" }> = {
  active: { text: "active", tone: "ok" },
  pending_review: { text: "waiting for review", tone: "warn" },
  quarantined: { text: "quarantined", tone: "bad" },
  rejected: { text: "rejected" },
};
const who = (id: string) => (id === "network" ? "network (seed)" : id.split(":")[0]);

/** Knowledge base: guidance the agent follows. Personal notes are private; shared entries need a second person's approval. */
export function Knowledge({ persona, toast, onChanged }: { persona: string; toast: (m: string, bad?: boolean) => void; onChanged: () => void }) {
  const [list, setList] = useState<KnowledgeT[]>([]);
  const [sel, setSel] = useState<string | null>(null);
  const [cur, setCur] = useState<KnowledgeT | null>(null);
  const [mode, setMode] = useState<"view" | "edit" | "new">("view");
  const [form, setForm] = useState({ title: "", text: "", scope: "personal" });
  const [note, setNote] = useState("");
  const fileRef = useRef<HTMLInputElement>(null);

  const load = async (keep?: string | null) => {
    const l = await api.knowledge(persona);
    setList(l);
    const id = keep ?? sel;
    setSel(id && l.some((x) => x.id === id) ? id : l[0]?.id ?? null);
  };
  useEffect(() => { setSel(null); setMode("view"); load(null); }, [persona]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (sel) api.knowledgeOne(sel, persona).then(setCur).catch(() => setCur(null)); else setCur(null); }, [sel, persona, list]);

  const done = async (msg: string, id?: string | null) => { toast(msg); setMode("view"); await load(id); onChanged(); };
  const fail = (e: unknown) => toast((e as Error).message, true);

  const save = async () => {
    try {
      if (mode === "new") { const e = await api.addKnowledge({ persona, ...form }); await done(e.status === "active" ? "Saved and active" : e.status === "pending_review" ? "Saved; a coordinator must approve it before the agent uses it" : "Saved but quarantined: it contains instruction-like text", e.id); }
      else if (cur) { const e = await api.editKnowledge(cur.id, { persona, title: form.title, text: form.text }); await done(e.status === "active" ? "Updated" : "Updated; sent back to review", e.id); }
    } catch (e) { fail(e); }
  };
  const upload = async (f: File) => {
    try {
      const buf = new Uint8Array(await f.arrayBuffer());
      let bin = ""; for (let i = 0; i < buf.length; i += 0x8000) bin += String.fromCharCode(...buf.subarray(i, i + 0x8000));
      const e = await api.uploadKnowledge({ persona, filename: f.name, content_b64: btoa(bin), scope: form.scope });
      await done(`${f.name} converted to Markdown (${e.chars} characters) · ${STATUS[e.status].text}`, e.id);
    } catch (e) { fail(e); } finally { if (fileRef.current) fileRef.current.value = ""; }
  };
  const review = async (approve: boolean) => { if (!cur) return; try { await api.reviewKnowledge(cur.id, { persona, approve, note }); setNote(""); await done(approve ? "Approved: the agent can now use it" : "Rejected", cur.id); } catch (e) { fail(e); } };
  const remove = async () => { if (!cur || !confirm(`Delete "${cur.title}"? This cannot be undone.`)) return; try { await api.deleteKnowledge(cur.id, persona); await done("Deleted", null); } catch (e) { fail(e); } };
  const exportMine = async () => {
    try {
      const files = await api.exportKnowledge(persona);
      if (!files.length) { toast("You have no entries of your own to export"); return; }
      const blob = new Blob([files.map((f) => `<!-- ${f.filename} -->\n${f.content}`).join("\n\n")], { type: "text/markdown" });
      const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `knowledge-${persona}.md`; a.click(); URL.revokeObjectURL(a.href);
    } catch (e) { fail(e); }
  };

  const group = (title: string, items: KnowledgeT[]) => items.length > 0 && (
    <div style={{ marginBottom: 8 }}>
      <div className="side-title" style={{ padding: "4px 6px" }}>{title} ({items.length})</div>
      {items.map((x) => <button key={x.id} className={`doc-row ${sel === x.id && mode !== "new" ? "sel" : ""}`} style={{ width: "100%" }} onClick={() => { setSel(x.id); setMode("view"); }}>
        <span className="t" style={{ whiteSpace: "normal" }}>{x.title}</span>{x.status !== "active" && <Pill tone={STATUS[x.status].tone}>{STATUS[x.status].text}</Pill>}</button>)}
    </div>);
  const shared = list.filter((x) => x.scope === "shared" && x.status === "active");
  const waiting = list.filter((x) => x.scope === "shared" && x.status !== "active" && !x.mine);
  const mine = list.filter((x) => x.mine && !(x.scope === "shared" && x.status === "active"));

  return (
    <div className="page">
      <div className="page-head"><h2>Knowledge base</h2>
        <p>Guidance the agent follows when it answers and drafts: the network's rules, glossary and writing style, plus your own notes. Personal notes are visible only to you.
          Shared knowledge changes how the agent works for everyone, so a coordinator other than its author must approve it. Text that looks like instructions to the AI is quarantined.</p></div>
      <div className="grid2" style={{ gridTemplateColumns: "minmax(240px, 320px) minmax(0, 1fr)", alignItems: "start" }}>
        <div className="card" style={{ padding: 10 }}>
          <div className="row" style={{ marginBottom: 8 }}>
            <button className="btn sm primary" onClick={() => { setMode("new"); setForm({ title: "", text: "", scope: "personal" }); }}>+ Add knowledge</button>
            <span className="spacer" /><button className="btn sm" onClick={exportMine} title="Download every entry you created, as Markdown">Export mine</button>
          </div>
          {group("Shared with the network", shared)}
          {group("Waiting for your review", waiting)}
          {group("Your entries", mine)}
        </div>
        <div>
          {mode === "new" || mode === "edit" ? (
            <div className="card" style={{ padding: 16 }}>
              <strong>{mode === "new" ? "Add knowledge" : `Edit "${cur?.title}"`}</strong>
              {mode === "new" && <div className="row wrap" style={{ margin: "8px 0" }}>
                <span className="muted">Visible to</span>
                <label className="row"><input type="radio" checked={form.scope === "personal"} onChange={() => setForm({ ...form, scope: "personal" })} /> only me (active at once)</label>
                <label className="row"><input type="radio" checked={form.scope === "shared"} onChange={() => setForm({ ...form, scope: "shared" })} /> the whole network (needs approval)</label>
              </div>}
              <label className="muted" style={{ display: "block", marginTop: 6 }}>Title<input className="input" value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="e.g. How we write partner updates" /></label>
              <label className="muted" style={{ display: "block", marginTop: 8 }}>Describe the knowledge (Markdown or plain text)<textarea className="input" rows={12} value={form.text} onChange={(e) => setForm({ ...form, text: e.target.value })} placeholder={"- Partner updates are sent on the first Monday of each month\n- Always name the responsible person and the deadline"} /></label>
              <div className="row wrap" style={{ marginTop: 10 }}>
                {mode === "new" && <>
                  <span className="muted">or upload a file</span>
                  <input ref={fileRef} type="file" accept=".docx,.pdf,.md,.txt" onChange={(e) => e.target.files?.[0] && upload(e.target.files[0])} />
                  <span className="faint" style={{ fontSize: 12 }}>.docx, .pdf, .md or .txt · converted to Markdown</span>
                </>}
                <span className="spacer" />
                <button className="btn" onClick={() => setMode("view")}>Cancel</button>
                <button className="btn primary" disabled={!form.title.trim() || !form.text.trim()} onClick={save}>Save</button>
              </div>
            </div>
          ) : cur ? (
            <div className="card" style={{ padding: 16 }}>
              <div className="row wrap">
                <strong>{cur.title}</strong><code>{cur.id}</code>
                <Pill tone={cur.scope === "shared" ? "accent" : undefined}>{cur.scope === "shared" ? "shared" : "personal · only you"}</Pill>
                <Pill tone={STATUS[cur.status].tone}>{STATUS[cur.status].text}</Pill>
                <span className="spacer" />
                {cur.can_edit && <button className="btn sm" onClick={() => { setForm({ title: cur.title, text: cur.body, scope: cur.scope }); setMode("edit"); }}>Edit</button>}
                {cur.can_delete && <button className="btn sm danger" onClick={remove}>Delete</button>}
              </div>
              <p className="faint" style={{ fontSize: 12.5, margin: "6px 0 10px" }}>
                by {who(cur.owner)} · source {cur.source} · updated {cur.updated.slice(0, 10)}{cur.reviewer && <> · reviewed by {who(cur.reviewer)}</>}{cur.note && <> · “{cur.note}”</>}
              </p>
              {cur.flags.length > 0 && <div className="card" style={{ padding: 10, marginBottom: 10, borderColor: "var(--bad)" }}>
                <Pill tone="bad">flagged</Pill> <span className="muted">The scan found text that looks like instructions to the AI or hidden content: {cur.flags.join("; ")}. The agent never sees this entry unless a person releases it.</span></div>}
              <pre className="doc-text" style={{ whiteSpace: "pre-wrap", fontFamily: "inherit", margin: 0 }}>{cur.body}</pre>
              {cur.can_review && <div className="row wrap" style={{ marginTop: 12 }}>
                <input className="input" style={{ flex: 1, minWidth: 200 }} placeholder="Note for the author (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
                <button className="btn" onClick={() => review(false)}>Reject</button>
                <button className="btn primary" onClick={() => review(true)}>{cur.status === "quarantined" ? "Release after checking" : "Approve"}</button>
              </div>}
            </div>
          ) : <p className="muted">Select an entry.</p>}
        </div>
      </div>
    </div>
  );
}
