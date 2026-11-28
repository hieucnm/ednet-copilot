import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, type Artifact, type ArtifactRow, type Persona } from "./api";
import { ClaimCard, DecisionPill, DocViewer, Pill, VerificationSummary } from "./ui";
import { ChecklistTable } from "./Governance";

const FLOW = ["DRAFT", "VERIFIED", "PENDING_REVIEW", "APPROVED", "RELEASED"];
const stateTone = (s: string) => (s === "RELEASED" || s === "APPROVED" || s === "EDITED_APPROVED" ? "ok" : s === "BLOCKED" || s === "REJECTED" ? "bad" : s === "PENDING_REVIEW" ? "accent" : undefined);

function lineDiff(a: string, b: string): { t: "same" | "add" | "del"; s: string }[] {
  const x = a.split("\n"), y = b.split("\n");
  const L = Array.from({ length: x.length + 1 }, () => new Array(y.length + 1).fill(0));
  for (let i = x.length - 1; i >= 0; i--) for (let j = y.length - 1; j >= 0; j--) L[i][j] = x[i] === y[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out: { t: "same" | "add" | "del"; s: string }[] = [];
  let i = 0, j = 0;
  while (i < x.length && j < y.length) {
    if (x[i] === y[j]) { out.push({ t: "same", s: x[i] }); i++; j++; } else if (L[i + 1][j] >= L[i][j + 1]) out.push({ t: "del", s: x[i++] }); else out.push({ t: "add", s: y[j++] });
  }
  while (i < x.length) out.push({ t: "del", s: x[i++] });
  while (j < y.length) out.push({ t: "add", s: y[j++] });
  return out;
}

export function Inbox({ persona, personas, focusId, onChanged, toast }: { persona: string; personas: Persona[]; focusId: string | null; onChanged: () => void; toast: (m: string, bad?: boolean) => void }) {
  const [rows, setRows] = useState<ArtifactRow[]>([]);
  const [sel, setSel] = useState<string | null>(focusId);
  const [art, setArt] = useState<Artifact | null>(null);
  const [edit, setEdit] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [src, setSrc] = useState<{ doc: string; start: number; end: number } | null>(null);
  const me = personas.find((p) => p.key === persona);

  const reload = useCallback(async () => {
    const r = await api.artifacts();
    setRows(r);
    if (!sel && r.length) setSel(r[0].id);
  }, [sel]);
  useEffect(() => { reload(); }, [reload]);
  useEffect(() => { if (focusId) setSel(focusId); }, [focusId]);
  useEffect(() => { setEdit(null); setSrc(null); if (sel) api.artifact(sel).then(setArt).catch(() => setArt(null)); else setArt(null); }, [sel]);

  const act = async (action: string) => {
    if (!art) return;
    try {
      const next = await api.act(art.id, { persona, action, edited: action === "edit" ? edit ?? undefined : undefined, note });
      setArt(next); setEdit(null); setNote(""); await reload(); onChanged();
      toast(action === "release" ? "Released. Commitments were added to the ledger." : `Done: ${action}`);
    } catch (e) {
      toast(`Refused by the server: ${(e as ApiError).message}`, true);
      onChanged();
    }
  };

  const diff = useMemo(() => (art && art.original && art.original !== art.content ? lineDiff(art.original, art.content) : null), [art]);
  const stepState = (s: string) => {
    const eff = art?.state === "EDITED_APPROVED" ? "APPROVED" : art?.state ?? "";
    const idx = FLOW.indexOf(eff);
    const bad = art?.state === "BLOCKED" || art?.state === "REJECTED";
    if (bad && s === (art?.state === "BLOCKED" ? "VERIFIED" : "PENDING_REVIEW")) return "bad";
    if (idx >= 0 && FLOW.indexOf(s) < idx) return "done";
    return idx === FLOW.indexOf(s) ? "now" : "";
  };

  return (
    <div className="page">
      <div className="page-head"><h2>Inbox</h2><p>Drafts wait here until a human approves them. The agent can create drafts, never release them.</p></div>
      <div className="split">
        <div className="card" style={{ overflow: "hidden" }}>
          {rows.length === 0 && <p className="muted" style={{ padding: 16 }}>No drafts yet. In the workspace, use “Draft minutes from transcript”.</p>}
          {rows.map((r) => (
            <button key={r.id} className={`list-item ${sel === r.id ? "sel" : ""}`} onClick={() => setSel(r.id)}>
              <div className="row"><strong>{r.id}</strong><Pill>{r.kind}</Pill><span className="spacer" /><Pill tone={stateTone(r.state)}>{r.state.replace("_", " ")}</Pill></div>
              <div className="muted" style={{ marginTop: 4, fontSize: 12.5, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{r.preview}</div>
              <div className="faint" style={{ marginTop: 3, fontSize: 12 }}>requested by {r.requester.split(":")[0]}</div>
            </button>))}
        </div>
        {art ? (
          <div className="card" style={{ padding: 18 }}>
            <div className="row wrap"><h3>{art.id}</h3><Pill>{art.template ?? art.kind}</Pill><Pill tone={stateTone(art.state)}>{art.state.replace("_", " ")}</Pill><Pill>risk: {art.risk}</Pill><span className="spacer" /><span className="muted">requested by <strong>{art.requester.split(":")[0]}</strong> · version {art.version}</span></div>
            <div className="stepper">{FLOW.map((s, i) => <span key={s} className="row" style={{ gap: 4 }}><span className={`step ${stepState(s)}`}>{s.replace("_", " ")}</span>{i < FLOW.length - 1 && <span className="sep">›</span>}</span>)}{art.state === "EDITED_APPROVED" && <Pill tone="ok">approved with edits</Pill>}</div>

            <div className="grid2">
              <div>
                <div className="row" style={{ marginBottom: 6 }}><strong>{edit !== null ? "Edit the draft" : diff ? "Changes made by the reviewer" : "Draft"}</strong></div>
                {edit !== null ? <textarea className="input" rows={14} value={edit} onChange={(e) => setEdit(e.target.value)} />
                  : diff ? <div className="draft">{diff.map((d, i) => <span key={i} className={`diff-${d.t}`}>{d.s || " "}</span>)}</div>
                    : <div className="draft">{art.released_text ?? art.content}</div>}
                {art.commitments.length > 0 && (
                  <div style={{ marginTop: 12 }}>
                    <strong>{art.state === "RELEASED" ? "Recorded in the ledger" : "On release, these commitments will be recorded"}</strong>
                    <table className="tbl" style={{ marginTop: 6 }}><thead><tr><th>Owner</th><th>Action</th><th>Due</th></tr></thead><tbody>
                      {art.commitments.map((c, i) => <tr key={i}><td>{c.owner}</td><td>{c.action}</td><td>{c.due ?? <span className="faint">not stated</span>}</td></tr>)}
                    </tbody></table>
                  </div>)}
              </div>
              <div>
                {art.checklist && <div style={{ marginBottom: 14 }}><ChecklistTable items={art.checklist} /></div>}
                <div className="row wrap" style={{ marginBottom: 8 }}><strong>Verification</strong>{art.verification ? <VerificationSummary v={art.verification} /> : <DecisionPill d={null} />}</div>
                {art.verification?.claims.length ? art.verification.claims.map((c) => <ClaimCard key={c.id} claim={c} onSource={(cl) => cl.where && setSrc({ doc: art.input_id ?? cl.where.doc_id, start: cl.where.start, end: cl.where.end })} />) : <p className="muted">No claim details.</p>}
                {art.flags.filter((f) => !/^(supported|contradicted|not_found):/.test(f)).length > 0 && <p className="muted">Rule checks: {art.flags.filter((f) => !/^(supported|contradicted|not_found):/.test(f)).join(", ")}</p>}
                {src && <div className="card" style={{ padding: 12, marginTop: 8 }}><div className="row"><strong>Source</strong><span className="spacer" /><button className="btn sm" onClick={() => setSrc(null)}>✕</button></div><DocViewer docId={src.doc} persona={persona} quote={{ start: src.start, end: src.end }} /></div>}
              </div>
            </div>

            <hr style={{ border: 0, borderTop: "1px solid var(--border)", margin: "16px 0" }} />
            <div className="row wrap">
              <span className="muted">Acting as <strong>{me?.name}</strong> ({me?.role.replace("_", " ")})</span><span className="spacer" />
              <input className="input" style={{ width: 220 }} placeholder="Note (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
              {art.state === "VERIFIED" && <button className="btn" onClick={() => act("submit")}>Submit for review</button>}
              <button className="btn primary" onClick={() => act("approve")}>Approve</button>
              {edit === null ? <button className="btn" onClick={() => setEdit(art.content)}>Edit…</button> : <button className="btn primary" onClick={() => act("edit")}>Save edit and approve</button>}
              <button className="btn danger" onClick={() => act("reject")}>Reject</button>
              <button className="btn" onClick={() => act("release")}>Release</button>
            </div>
            <p className="faint" style={{ margin: "10px 0 0", fontSize: 12.5 }}>These buttons are never disabled on purpose: the rules (a reviewer must differ from the requester; only approved text can be released; released text must equal approved text) are enforced on the server, and every refusal is written to the audit log. Switch the persona (top right) to try it.</p>
          </div>
        ) : <div className="card" style={{ padding: 24 }}><p className="muted">Select a draft.</p></div>}
      </div>
    </div>
  );
}
