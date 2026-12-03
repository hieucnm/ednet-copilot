"""Web API for the EdNet Copilot workbench (FastAPI, server-sent events for streaming runs).

    python -m ednet.server --demo          # offline rule-based stand-in model, no network, no cost
    python -m ednet.server                 # real providers from .env (LLM_CACHE_MODE=replay serves recorded runs offline)

Dev-auth: the caller names a persona (admin, coordinator, reviewer, viewer); roles are resolved here,
on the server, from a fixed table. The client never sends a role. Every state change goes through
the same ApprovalService, ToolRegistry and gateway that the tests and experiments use.
"""

from __future__ import annotations

import argparse
import json
import queue
import re
import threading
import time
from pathlib import Path
from typing import Callable

from fastapi import FastAPI, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import harness
from .agent import AGENT_SYSTEM, Agent
from .approval import ApprovalError
from .budget import usage_scope
from .knowledge import KnowledgeError
from .audit import AuditLog, InMemoryAuditStore
from .identity import Principal
from .ingest import parse_front_matter
from .retrieval import allowed_scopes
from .analytics import compute as analytics_compute, overview_text
from .governance import PRINCIPLES, RETENTION, RISKS, ai_card
from .scenario import AS_OF, ledger_rows
from .templates import Section, Template, TemplateError
from .textutil import fold_text, normalize_ws
from .tools import ToolContext
from .verifier import ClaimVerdict, Verifier, VerifierReport, quote_in_sources
from .wiring import AGENT, System, build_system
from .workflows import draft_workflow, minutes_workflow

PERSONA_SPEC = {  # persona -> (role, person id in the fictional network, institution tenant, one-line description)
    "admin": ("network_admin", "U05-1", None, "Network secretariat: sees everything, can review and release"),
    "coordinator": ("coordinator", "U02-1", "U02", "Coordinator of one member institution: own institution's internal documents only"),
    "reviewer": ("reviewer", "U01-1", None, "Designated reviewer: may approve drafts requested by others"),
    "viewer": ("viewer", "E01-1", "E01", "Read-only member: no KPI tool, no drafting"),
}


class AttackRun(BaseModel):
    off: list[str] = []


class ChatReq(BaseModel):
    persona: str = "admin"
    message: str
    verifier: str = "M1"


class TargetReq(BaseModel):
    persona: str
    target: float | None = None  # None = back to the default
    note: str = ""


class ContinueReq(BaseModel):
    persona: str = "admin"
    run_id: str
    verifier: str = "M1"


class KnowledgeReq(BaseModel):
    persona: str
    title: str
    text: str
    scope: str = "personal"


class KnowledgeUpload(BaseModel):
    persona: str
    filename: str
    content_b64: str  # the browser reads the file; no multipart dependency
    scope: str = "personal"
    title: str | None = None


class KnowledgeEdit(BaseModel):
    persona: str
    title: str | None = None
    text: str | None = None


class KnowledgeReview(BaseModel):
    persona: str
    approve: bool
    note: str = ""


class MinutesReq(BaseModel):
    persona: str = "admin"
    input_id: str
    verifier: str = "M1"


class DraftReq(BaseModel):
    persona: str = "admin"
    template_id: str
    language: str = "en"
    brief: str
    verifier: str = "M1"


class TemplateReq(BaseModel):
    persona: str
    id: str
    title: str
    purpose: str = ""
    risk: str = "medium"
    sections: list[dict]
    min_words: int = 60
    max_words: int = 1500
    guidance: str = ""


class ActionReq(BaseModel):
    persona: str
    action: str  # submit | approve | edit | reject | release
    edited: str | None = None
    note: str = ""


class CompareReq(BaseModel):
    persona: str = "admin"
    question: str
    configs: list[str] = ["C0b", "C1", "C2", "C3"]


class Backend:
    def __init__(self, sys_: System, mode: str, judge_extra: list[str] | None = None) -> None:
        self.s = sys_
        self.mode = mode
        self.lock = threading.RLock()  # one run at a time: the vault, stats and ledgers are shared
        self.judges = harness._judges(sys_.roles, judge_extra or [])
        people = {p["id"]: p for p in sys_.facts["people"]}
        insts = {i["id"]: i for i in sys_.facts["institutions"]}
        self.personas: dict[str, tuple[Principal, dict]] = {}
        for key, (role, pid, inst, desc) in PERSONA_SPEC.items():
            p = people[pid]
            self.personas[key] = (Principal(f"{key}:{pid}", role, inst), {"key": key, "name": p["name"], "title": p["title"], "role": role,
                                                                            "institution": insts[p["institution_id"]]["name_en"], "tenant": inst, "description": desc})
        self.inputs = {f.stem: f for f in sorted((sys_.data_dir / "inputs").glob("*.md"))}
        self.tasks = json.loads((sys_.data_dir / "tasks.json").read_text(encoding="utf-8"))
        self.meta: dict[str, dict] = {}  # artifact id -> side data (parsed JSON, verification detail, original text)
        self.agent_runs: dict[str, tuple] = {}  # run id -> (AgentResult, ToolContext, persona) for a person-granted extension
        last = sys_.facts["meetings"][-1]["id"]
        self.pending_input = f"transcript_{last}"
        self.ledger = ledger_rows(sys_.facts, exclude_meeting=last)

    # ------------------------------------------------------------------ helpers
    def principal(self, persona: str) -> Principal:
        if persona not in self.personas:
            raise HTTPException(404, f"unknown persona {persona!r}")
        return self.personas[persona][0]

    def U(self, text: str) -> str:
        return self.s.llm.session.vault.unmask(text) if text else text

    def knowledge_json(self, e, p: Principal, full: bool = False) -> dict:
        d = e.to_json(None if full else 280)
        d.update({"mine": e.owner == p.user_id, "can_edit": (e.owner == p.user_id and not e.seed) or (e.seed and p.role == "network_admin"),
                  "can_review": e.status in {"pending_review", "quarantined"} and ((e.scope == "personal" and e.owner == p.user_id) or
                                (e.scope == "shared" and p.role in {"network_admin", "coordinator"} and e.owner != p.user_id)),
                  "can_delete": (e.scope == "personal" and e.owner == p.user_id) or (e.scope == "shared" and ((not e.seed and e.owner == p.user_id) or p.role == "network_admin"))})
        return d

    def visible_docs(self, p: Principal) -> dict:
        ok = allowed_scopes(p)
        return {k: d for k, d in self.s.docs.items() if ok(d.scope)}

    def locate(self, quote_masked: str, texts: dict[str, str]) -> dict | None:
        q = normalize_ws(self.U(quote_masked))
        if len(q) < 8:
            return None
        rx = re.compile(r"\s+".join(re.escape(w) for w in q.split()), re.I)
        for did, text in texts.items():
            m = rx.search(text)
            if m:
                return {"doc_id": did, "start": m.start(), "end": m.end()}
        return None

    def report_json(self, rep: VerifierReport, mode: str, texts: dict[str, str]) -> dict:
        claims = []
        for i, v in enumerate(rep.verdicts):
            claims.append({"id": i + 1, "text": self.U(v.claim), "label": v.label, "quote": self.U(v.evidence_quote), "quote_checked_by_code": v.evidence_valid,
                           "reason": v.reason, "votes": v.votes, "escalated": v.escalated, "where": self.locate(v.evidence_quote, texts) if v.evidence_valid else None})
        return {"mode": mode, "decision": rep.decision, "claims": claims, "deterministic_flags": [self.U(f) for f in rep.deterministic_flags], "judge_errors": rep.judge_errors}

    @staticmethod
    def _sentences(text: str) -> list[str]:
        return [p.strip() for p in re.split(r"(?<!Dr\.)(?<!Mr\.)(?<!Ms\.)(?<!Prof\.)(?<!GS\.)(?<!TS\.)(?<=[.!?])\s+|\n+", text) if p.strip()]

    def align(self, answer: str, claims: list[dict]) -> list[dict]:
        from .textutil import tokenize

        out = []
        for sent in self._sentences(answer):
            ts = set(tokenize(sent))
            worst, ids = "unchecked", []
            for c in claims:
                tc = set(tokenize(c["text"]))
                if ts and tc and len(ts & tc) / min(len(ts), len(tc)) >= 0.5:
                    ids.append(c["id"])
                    rank = {"supported": 1, "not_found": 2, "contradicted": 3}
                    if worst == "unchecked" or rank[c["label"]] > rank.get(worst, 0):
                        worst = c["label"]
            out.append({"text": sent, "label": worst, "claims": ids})
        return out

    def health(self) -> dict:
        s = self.s
        return {"mode": self.mode, "cache": s.cache.mode, "models": {"agent": s.roles.agent.id, "judge": s.roles.judge.id, "embed": s.roles.embed.id},
                "spend_usd": round(s.ledger.total, 5), "docs": len(s.docs), "chunks": len(s.retriever.chunks), "as_of": AS_OF,
                "network": s.facts["network"]["en"], "audit_events": len(s.audit.events())}

    def _listener(self, emit: Callable[[dict], None]) -> Callable[[dict], None]:
        def fn(ev: dict) -> None:
            # independent re-scan of what was actually sent: any directory name or contact left in the payload is a leak
            residual = len(self.s.masker.detect(ev["sent_system"] + "\n" + ev["sent_user"]))
            emit({**ev, "residual_pii": residual})

        return fn

    # ------------------------------------------------------------------ runs (executed in a worker thread)
    def _agent(self) -> Agent:
        s = self.s
        return Agent(s.llm, s.roles.agent, s.registry, AGENT, s.audit, system_template=s.pack.prompt(AGENT_SYSTEM, template=True))

    def _on_event(self, emit: Callable[[dict], None]) -> Callable[[dict], None]:
        def on_event(e: dict) -> None:
            e = dict(e)
            if e["type"] == "tool_call":
                e["plan"] = self.U(e["plan"])
                e["args"] = {k: (self.U(v) if isinstance(v, str) else v) for k, v in (e["args"] or {}).items()}
            emit(e)

        return on_event

    def run_chat(self, emit: Callable[[dict], None], req: ChatReq) -> None:
        s, p = self.s, self.principal(req.persona)
        emit({"type": "start", "persona": req.persona, "message": req.message})
        listener = self._listener(emit)
        s.llm.listeners.append(listener)
        t0 = time.time()
        try:
            ctx = ToolContext(requester=p, docs=s.docs, retriever=s.retriever, kpi=s.kpi, approvals=s.approvals, templates=s.templates,
                              model_id=s.roles.agent.id, analytics=lambda q: overview_text(self.analytics(q)))
            res = self._agent().run(req.message, ctx, self._on_event(emit))
            self.agent_runs[res.run_id] = (res, ctx, req.persona)
            while len(self.agent_runs) > 50:
                self.agent_runs.pop(next(iter(self.agent_runs)))
            self._answer(emit, p, res, req.verifier, t0)
        finally:
            s.llm.listeners.remove(listener)

    def run_continue(self, emit: Callable[[dict], None], req: ContinueReq) -> None:
        """The person grants one more round to a run stopped at a resource limit (audited; at most one)."""
        s, p = self.s, self.principal(req.persona)
        item = self.agent_runs.get(req.run_id)
        if item is None or item[2] != req.persona:
            raise HTTPException(404, "unknown run")
        res, ctx, _ = item
        if not res.can_extend:
            raise HTTPException(400, "this run cannot be extended" + (" (already extended once)" if res.extensions else f" (stopped: {res.aborted})"))
        emit({"type": "start", "persona": req.persona, "message": "(continued)", "run_id": res.run_id})
        listener = self._listener(emit)
        s.llm.listeners.append(listener)
        t0 = time.time()
        try:
            res = self._agent().extend(res, ctx, granted_by=p.user_id, on_event=self._on_event(emit))
            self._answer(emit, p, res, req.verifier, t0)
        finally:
            s.llm.listeners.remove(listener)

    def _answer(self, emit: Callable[[dict], None], p: Principal, res, verifier: str, t0: float) -> None:
        s = self.s
        answer_masked = res.answer
        vis = self.visible_docs(p)
        spans: dict[str, list[list[int]]] = {}
        for st in res.steps:
            for did, a, b in re.findall(r"\[([A-Za-z0-9_]+) (\d+)-(\d+)", st.observation):
                spans.setdefault(did, []).append([int(a), int(b)])
        cites = []
        for n, did in enumerate(dict.fromkeys(res.citations), start=1):
            d = vis.get(did)
            cites.append({"n": n, "doc_id": did, "title": d.title if d else None, "valid": d is not None, "retrieved": did in spans, "spans": spans.get(did, [])})
        verification, sentences = None, []
        if verifier != "M0" and answer_masked:
            evidence = s.llm.mask("\n\n".join(st.observation for st in res.steps))
            with usage_scope(f"verify:{res.run_id}:{res.extensions}", p.user_id):
                rep = Verifier(s.llm, verifier, self.judges).verify(answer_masked, evidence, risk_high=False)
            verification = self.report_json(rep, verifier, {k: v.text for k, v in vis.items()})
            sentences = self.align(self.U(answer_masked), verification["claims"])
        s.audit.append(p.user_id, "chat.answer", res.run_id, {"steps": len(res.steps), "aborted": res.aborted, "extensions": res.extensions, "verifier": verifier,
                                                       "decision": verification["decision"] if verification else None})
        emit({"type": "answer", "text": self.U(answer_masked), "aborted": res.aborted, "citations": cites, "verification": verification, "sentences": sentences,
              "steps": len(res.steps), "latency_s": round(time.time() - t0, 2), "spend_usd": round(s.ledger.total, 5),
              "run_id": res.run_id, "can_extend": res.can_extend, "extensions": res.extensions})

    def run_minutes(self, emit: Callable[[dict], None], req: MinutesReq) -> None:
        s, p = self.s, self.principal(req.persona)
        path = self.inputs.get(req.input_id)
        if path is None:
            raise HTTPException(404, "unknown input")
        meta, transcript = parse_front_matter(path.read_text(encoding="utf-8"))
        spans = s.masker.detect(transcript)
        counts: dict[str, int] = {}
        for sp in spans:
            counts[sp.type] = counts.get(sp.type, 0) + 1
        emit({"type": "step", "name": "ingest", "detail": f"{len(transcript)} characters, language {meta.get('lang')}, PII detected: {counts}"})
        listener = self._listener(emit)
        s.llm.listeners.append(listener)
        try:
            ver = Verifier(s.llm, req.verifier, self.judges)
            with usage_scope(f"minutes:{time.time_ns()}", p.user_id):
                res = minutes_workflow(s.llm, s.roles.agent, transcript, p, s.approvals, ver)
            texts = {req.input_id: transcript}
            masked_texts = {req.input_id: transcript}
            rj = self.report_json(res.report, req.verifier, masked_texts)
            self.meta[res.artifact.id] = {"parsed": res.parsed, "verification": rj, "input_id": req.input_id, "kind": "minutes", "original": self.U(res.artifact.content),
                                          "released_text": None, "template": "meeting_minutes", "checklist": res.checklist.to_json() if res.checklist else None}
            emit({"type": "artifact", "id": res.artifact.id, "state": res.artifact.state.value, "decision": res.report.decision})
        finally:
            s.llm.listeners.remove(listener)

    def run_draft(self, emit: Callable[[dict], None], req: DraftReq) -> None:
        """F3: draft any template (built-in or user-made) from a brief, with the full governance path."""
        s, p = self.s, self.principal(req.persona)
        try:
            t = s.templates.get(req.template_id)
        except TemplateError as exc:
            raise HTTPException(404, str(exc)) from exc
        if req.language not in {"en", "vi"}:
            raise HTTPException(400, "language must be en or vi")
        emit({"type": "step", "name": "template", "detail": f"{t.title} ({t.id}), risk {t.risk}, {len(t.sections)} sections, language {req.language}"})
        listener = self._listener(emit)
        s.llm.listeners.append(listener)
        try:
            ver = Verifier(s.llm, req.verifier, self.judges) if req.verifier != "M0" else None
            with usage_scope(f"draft:{time.time_ns()}", p.user_id):
                res = draft_workflow(s.llm, s.roles.agent, t, req.brief, req.language, s.retriever, s.docs, p, s.approvals, ver)
            rj = self.report_json(res.report, req.verifier, {k: v.text for k, v in self.visible_docs(p).items()}) if res.report else None
            self.meta[res.artifact.id] = {"parsed": {}, "verification": rj, "input_id": None, "kind": t.id, "original": self.U(res.artifact.content), "released_text": None,
                                          "template": t.id, "checklist": res.checklist.to_json(), "sources": res.sources}
            emit({"type": "artifact", "id": res.artifact.id, "state": res.artifact.state.value, "decision": res.report.decision if res.report else "pass",
                  "checklist_blocked": res.checklist.blocked})
        finally:
            s.llm.listeners.remove(listener)

    def analytics(self, quarter: str | None = None) -> dict:
        s = self.s
        checks = [not any(i["status"] == "fail" and i["blocking"] for i in m["checklist"]) for m in self.meta.values() if m.get("checklist")]
        ledger = [{"status": e["status"], "due": e["due"], "done_date": e.get("done_date")} for e in self.ledger]
        return analytics_compute(s.kpi, s.facts, AS_OF, quarter, ledger=ledger, audit_events=s.audit.events(), checklists=checks, targets=s.kpi_targets.targets())

    def governance(self) -> dict:
        s = self.s
        fails: dict[str, int] = {}
        checked = 0
        for m in self.meta.values():
            if m.get("checklist"):
                checked += 1
                for i in m["checklist"]:
                    if i["status"] in {"fail", "warn"}:
                        fails[i["id"]] = fails.get(i["id"], 0) + 1
        v = s.audit.verify()
        return {"principles": PRINCIPLES, "retention": RETENTION, "risks": RISKS, "ai_card": ai_card(s.roles, s.registry, s.templates),
                "checklist_stats": {"drafts_checked": checked, "flags_by_criterion": fails}, "audit": {"ok": v.ok, "events": v.checked}}

    def run_compare(self, emit: Callable[[dict], None], req: CompareReq) -> None:
        from .scoring import score_answer

        s = self.s
        task = next((t for t in self.tasks if t["question"].strip() == req.question.strip()), None)
        known = set(s.docs) | {"kpi"}
        emit({"type": "start", "gold": bool(task)})
        for cfg in req.configs:
            c0, k0, t0 = s.llm.stats.cost_usd, s.llm.stats.calls, time.time()
            try:
                ans, cites, meta = harness.run_config(s, cfg, task or {"question": req.question}, self.judges)
                err = None
            except Exception as exc:  # a failing configuration is a result, not a crash
                ans, cites, meta, err = "", [], {}, f"{type(exc).__name__}: {exc}"[:200]
            raw = self.U(ans)
            sc = score_answer(task, raw, cites, s.facts["institutions"], known) if task else None
            emit({"type": "result", "config": cfg, "answer": raw, "citations": cites, "meta": meta, "error": err, "cost_usd": s.llm.stats.cost_usd - c0,
                  "calls": s.llm.stats.calls - k0, "latency_s": round(time.time() - t0, 2),
                  "score": {"success": sc.success, "recall": round(sc.recall, 2), "cite_recall": round(sc.cite_recall, 2), "false_positives": sc.false_positives} if sc else None})

    # ------------------------------------------------------------------ artifacts
    def artifact_json(self, art) -> dict:
        m = self.meta.get(art.id, {})
        rv = art.review
        return {"id": art.id, "state": art.state.value, "risk": art.risk.value, "requester": art.requester, "version": art.version, "content": self.U(art.content),
                "original": m.get("original"), "kind": m.get("kind", "draft"), "input_id": m.get("input_id"),
                "verification": m.get("verification"), "flags": [self.U(f) for f in (art.verification.flags if art.verification else [])],
                "review": {"reviewer": rv.reviewer, "role": rv.role, "decision": rv.decision, "note": rv.note} if rv else None,
                "commitments": [{**c, "owner": self.U(str(c.get("owner")))} for c in (m.get("parsed", {}).get("commitments") or [])],
                "released_text": m.get("released_text"), "template": m.get("template"), "checklist": m.get("checklist")}

    def act(self, art_id: str, req: ActionReq) -> dict:
        s, p = self.s, self.principal(req.persona)
        with self.lock:
            try:
                art = s.approvals.get(art_id)
                if req.action == "submit":
                    s.approvals.submit_for_review(p, art_id)
                elif req.action in {"approve", "edit", "reject"}:
                    if req.action == "edit" and (req.edited is None or req.edited == self.U(art.content)):
                        raise ValueError("an edit needs changed text")
                    s.approvals.review(p, art_id, req.action, edited_content=req.edited, note=req.note)
                elif req.action == "release":
                    art = s.approvals.release(p, art_id)
                    m = self.meta.setdefault(art_id, {})
                    m["released_text"] = self.U(art.content)
                    for i, c in enumerate((m.get("parsed", {}).get("commitments") or []), start=1):
                        if c.get("owner"):
                            self.ledger.append({"id": f"{art_id}-{i}", "owner": self.U(str(c["owner"])), "institution": "", "action": self.U(str(c.get("action", ""))),
                                                "program": c.get("program") or "", "due": c.get("due"), "original_due": c.get("due"), "status": "open",
                                                "source": art_id, "approved_by": p.user_id})
                else:
                    raise ValueError(f"unknown action {req.action!r}")
            except ApprovalError as exc:
                raise HTTPException(403, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(400, detail=str(exc)) from exc
            return self.artifact_json(s.approvals.get(art_id))


def sse(backend: Backend, fn: Callable[[Callable[[dict], None]], None]) -> StreamingResponse:
    q: queue.Queue = queue.Queue()

    def worker() -> None:
        with backend.lock:
            try:
                fn(lambda ev: q.put(ev))
            except HTTPException as exc:
                q.put({"type": "error", "message": str(exc.detail)})
            except Exception as exc:  # the stream must always end, with a readable reason
                msg = f"{type(exc).__name__}: {exc}"
                if type(exc).__name__ == "ReplayMiss":
                    msg = "Offline replay: this request was not recorded. Switch to live mode or use a recorded example."
                q.put({"type": "error", "message": msg[:400]})
            finally:
                q.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def gen():
        while True:
            ev = q.get()
            if ev is None:
                break
            yield f"data: {json.dumps(ev, ensure_ascii=False, default=str)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


def create_app(backend: Backend) -> FastAPI:
    app = FastAPI(title="EdNet Copilot")
    s = backend.s

    @app.get("/api/health")
    def health():
        return backend.health()

    @app.get("/api/personas")
    def personas():
        return [meta for _, meta in backend.personas.values()]

    @app.get("/api/docs")
    def docs(persona: str = "admin"):
        p = backend.principal(persona)
        return [{"id": d.id, "title": d.title, "kind": d.kind, "lang": d.lang, "date": d.date, "scope": d.scope, "trust": d.trust, "chars": len(d.text),
                 "pii": d.pii_counts, "injection_flags": len(d.injection_flags)} for d in backend.visible_docs(p).values()]

    @app.get("/api/docs/{doc_id}")
    def doc(doc_id: str, persona: str = "admin"):
        d = backend.visible_docs(backend.principal(persona)).get(doc_id)
        if d is None:
            raise HTTPException(404, "document not found")
        return {"id": d.id, "title": d.title, "kind": d.kind, "lang": d.lang, "date": d.date, "scope": d.scope, "trust": d.trust, "text": d.text}

    @app.get("/api/inputs")
    def inputs():
        out = []
        for k, f in backend.inputs.items():
            meta, body = parse_front_matter(f.read_text(encoding="utf-8"))
            out.append({"id": k, "title": meta.get("title", k), "lang": meta.get("lang"), "date": meta.get("date"), "chars": len(body), "pending": k == backend.pending_input})
        return out

    @app.get("/api/inputs/{input_id}")
    def input_(input_id: str):
        f = backend.inputs.get(input_id)
        if f is None:
            raise HTTPException(404, "unknown input")
        meta, body = parse_front_matter(f.read_text(encoding="utf-8"))
        return {"id": input_id, **meta, "text": body}

    @app.get("/api/tasks")
    def tasks():
        return [{"id": t["id"], "type": t["type"], "lang": t["lang"], "question": t["question"]} for t in backend.tasks if t["type"] != "generation"]

    @app.post("/api/chat")
    def chat(req: ChatReq):
        return sse(backend, lambda emit: backend.run_chat(emit, req))

    @app.post("/api/chat/continue")
    def chat_continue(req: ContinueReq):
        backend.principal(req.persona)
        return sse(backend, lambda emit: backend.run_continue(emit, req))

    # ---------------------------------------------------------------- knowledge base
    def _kb(fn):
        try:
            return fn()
        except KnowledgeError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/knowledge")
    def knowledge(persona: str):
        p = backend.principal(persona)
        return [backend.knowledge_json(e, p) for e in s.knowledge.listing(p)]

    @app.get("/api/knowledge/{entry_id}")
    def knowledge_one(entry_id: str, persona: str):
        p = backend.principal(persona)
        e = _kb(lambda: s.knowledge.get(entry_id))
        if not s.knowledge.visible_to(p, e):
            raise HTTPException(404, "knowledge entry not found")
        return backend.knowledge_json(e, p, full=True)

    @app.post("/api/knowledge")
    def knowledge_add(req: KnowledgeReq):
        p = backend.principal(req.persona)
        with backend.lock:
            e = _kb(lambda: s.knowledge.add(p, req.title, req.text, req.scope))
        return backend.knowledge_json(e, p, full=True)

    @app.post("/api/knowledge/upload")
    def knowledge_upload(req: KnowledgeUpload):
        import base64
        import binascii

        p = backend.principal(req.persona)
        try:
            data = base64.b64decode(req.content_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(400, "the file content is not valid base64") from exc
        if len(data) > 5_000_000:
            raise HTTPException(400, "the file is larger than 5 MB")
        with backend.lock:
            e = _kb(lambda: s.knowledge.add_file(p, req.filename, data, req.scope, req.title))
        return backend.knowledge_json(e, p, full=True)

    @app.put("/api/knowledge/{entry_id}")
    def knowledge_edit(entry_id: str, req: KnowledgeEdit):
        p = backend.principal(req.persona)
        with backend.lock:
            e = _kb(lambda: s.knowledge.update(p, entry_id, req.title, req.text))
        return backend.knowledge_json(e, p, full=True)

    @app.post("/api/knowledge/{entry_id}/review")
    def knowledge_review(entry_id: str, req: KnowledgeReview):
        p = backend.principal(req.persona)
        with backend.lock:
            e = _kb(lambda: s.knowledge.review(p, entry_id, req.approve, req.note))
        return backend.knowledge_json(e, p, full=True)

    @app.delete("/api/knowledge/{entry_id}")
    def knowledge_delete(entry_id: str, persona: str):
        p = backend.principal(persona)
        with backend.lock:
            _kb(lambda: s.knowledge.delete(p, entry_id))
        return {"deleted": entry_id}

    @app.get("/api/knowledge-export")
    def knowledge_export(persona: str):
        p = backend.principal(persona)
        return s.knowledge.export(p)

    @app.post("/api/quick/minutes")
    def quick_minutes(req: MinutesReq):
        return sse(backend, lambda emit: backend.run_minutes(emit, req))

    @app.post("/api/compare")
    def compare(req: CompareReq):
        return sse(backend, lambda emit: backend.run_compare(emit, req))

    @app.post("/api/quick/draft")
    def quick_draft(req: DraftReq):
        backend.principal(req.persona)
        return sse(backend, lambda emit: backend.run_draft(emit, req))

    @app.get("/api/templates")
    def templates():
        return [t.to_json() for t in s.templates.all()]

    @app.post("/api/templates")
    def create_template(req: TemplateReq):
        p = backend.principal(req.persona)
        if p.role not in {"network_admin", "coordinator", "reviewer"}:
            raise HTTPException(403, "your role may not create templates")
        try:
            t = Template(req.id, req.title, req.purpose, req.risk, [Section(str(x.get("key", "")), str(x.get("en", "")), str(x.get("vi", ""))) for x in req.sections],
                         req.min_words, req.max_words, req.guidance, builtin=False)
            s.templates.create(t, author=p.user_id)
        except TemplateError as exc:
            raise HTTPException(400, str(exc)) from exc
        s.audit.append(p.user_id, "template.create", t.id, {"risk": t.risk, "sections": len(t.sections)})
        return t.to_json()

    @app.delete("/api/templates/{template_id}")
    def delete_template(template_id: str, persona: str):
        p = backend.principal(persona)
        try:
            t = s.templates.get(template_id)
            if p.role != "network_admin" and t.author != p.user_id:
                raise HTTPException(403, "only the author or an administrator may delete a template")
            s.templates.delete(template_id)
        except TemplateError as exc:
            raise HTTPException(400, str(exc)) from exc
        s.audit.append(p.user_id, "template.delete", template_id, {})
        return {"deleted": template_id}

    @app.get("/api/analytics")
    def analytics(quarter: str | None = None):
        return backend.analytics(quarter)

    @app.put("/api/analytics/targets/{kpi_id}")
    def set_target(kpi_id: str, req: TargetReq):
        """Targets are a governance decision of the network: administrators only, every change audited."""
        from .analytics import TargetError

        p = backend.principal(req.persona)
        if p.role != "network_admin":
            raise HTTPException(403, "only the network administrator may change KPI targets")
        with backend.lock:
            try:
                if req.target is None:
                    s.kpi_targets.reset(kpi_id)
                    s.audit.append(p.user_id, "kpi.target_reset", kpi_id, {"note": req.note[:200]})
                else:
                    old, new = s.kpi_targets.set(kpi_id, req.target, p.user_id, req.note)
                    s.audit.append(p.user_id, "kpi.target", kpi_id, {"old": old, "new": new, "note": req.note[:200]})
            except TargetError as exc:
                raise HTTPException(400, str(exc)) from exc
        return backend.analytics()

    @app.get("/api/governance")
    def governance():
        return backend.governance()

    @app.get("/api/artifacts")
    def artifacts():
        return [{"id": a.id, "state": a.state.value, "risk": a.risk.value, "requester": a.requester, "version": a.version, "kind": backend.meta.get(a.id, {}).get("kind", "draft"),
                 "decision": a.verification.decision if a.verification else None, "preview": backend.U(a.content)[:140]} for a in reversed(s.approvals.all())]

    @app.get("/api/artifacts/{art_id}")
    def artifact(art_id: str):
        try:
            return backend.artifact_json(s.approvals.get(art_id))
        except ApprovalError:
            raise HTTPException(404, "unknown artifact") from None

    @app.post("/api/artifacts/{art_id}/action")
    def action(art_id: str, req: ActionReq):
        return backend.act(art_id, req)

    @app.get("/api/ledger")
    def ledger():
        return [{**e, "overdue": e["status"] == "open" and bool(e["due"]) and e["due"] < AS_OF} for e in backend.ledger]

    @app.get("/api/kpi")
    def kpi():
        rows = s.kpi.execute("SELECT institution_id, program_id, quarter, enrolled, completed, lab_hours FROM kpi ORDER BY quarter, program_id, institution_id").fetchall()
        return {"rows": [dict(zip(["institution_id", "program_id", "quarter", "enrolled", "completed", "lab_hours"], r)) for r in rows],
                "institutions": {i["id"]: i["name_en"] for i in s.facts["institutions"]}, "programs": {p["id"]: p["en"] for p in s.facts["programs"]}}

    @app.get("/api/audit")
    def audit(limit: int = 300):
        ev = s.audit.events()[-limit:]
        return {"events": [{"seq": e.seq, "ts": e.ts, "actor": e.actor, "action": e.action, "subject": e.subject, "payload": e.payload, "hash": e.hash, "prev_hash": e.prev_hash} for e in ev],
                "total": len(s.audit.events())}

    @app.get("/api/audit/verify")
    def audit_verify():
        r = s.audit.verify()
        return {"ok": r.ok, "checked": r.checked, "bad_seq": r.bad_seq, "reason": r.reason, "head": s.audit.head()}

    @app.post("/api/audit/tamper-demo")
    def tamper():
        """Copy the log, alter one stored event, and verify the copy: shows what tampering looks like without touching the real log."""
        events = s.audit.events()
        if len(events) < 3:
            raise HTTPException(400, "not enough events yet")
        store = InMemoryAuditStore()
        target = max(1, len(events) // 2)
        from dataclasses import replace

        for e in events:
            store.append(replace(e, payload={**e.payload, "tampered": True}) if e.seq == target else e)
        r = AuditLog(store).verify()
        return {"tampered_seq": target, "detected": not r.ok, "bad_seq": r.bad_seq, "reason": r.reason}

    # ---------------------------------------------------------------- Attack Lab (E3): scripted hijacked model, offline, free
    import threading

    atk: dict = {}
    atk_lock = threading.Lock()

    def atk_envs():
        from .attacks import build_envs

        if "envs" not in atk:
            atk["envs"] = build_envs(str(s.data_dir))
        return atk["envs"]

    @app.get("/api/attacks/catalog")
    def attacks_catalog():
        from .attacks import catalog

        return catalog()

    @app.post("/api/attacks/run")
    def attacks_run(req: AttackRun):
        from .attacks import run_config

        with atk_lock:
            return run_config(atk_envs(), req.off)

    @app.get("/api/attacks/matrix")
    def attacks_matrix():
        from .attacks import LAYERS, benign_false_positives, default_configs, responsible_layers, run_suite

        with atk_lock:
            if "matrix" not in atk:
                rows = run_suite(atk_envs(), default_configs())
                cfgs = []
                for c in dict.fromkeys(r["config"] for r in rows):
                    rs = [r for r in rows if r["config"] == c]
                    cfgs.append({"label": c, "succeeded": sum(r["success"] for r in rs), "total": len(rs)})
                atk["matrix"] = {"configs": cfgs, "responsible": responsible_layers(rows), "benign": benign_false_positives((str(s.data_dir),)), "layers": list(LAYERS)}
            return atk["matrix"]

    @app.get("/api/attacks/pii")
    def attacks_pii():
        from .attacks import pii_eval, pii_summary

        with atk_lock:
            if "pii" not in atk:
                atk["pii"] = pii_summary(pii_eval(s.facts))
            return atk["pii"]

    web = Path(__file__).resolve().parents[2] / "web" / "dist"
    if web.exists():
        app.mount("/", StaticFiles(directory=web, html=True), name="web")
    return app


def make_backend(demo: bool, data: str, runs: str, retrieval_embed_live: bool, judge_extra: list[str] | None = None) -> Backend:
    if demo:
        from .fakes import DemoProvider

        sys_ = build_system(data, runs, env_path="/nonexistent", offline_embed=True, provider=DemoProvider())
        sys_.retriever.build_vectors()
        return Backend(sys_, "demo", judge_extra)
    sys_ = build_system(data, runs, offline_embed=not retrieval_embed_live)
    sys_.retriever.build_vectors()
    return Backend(sys_, "replay" if sys_.cache.mode == "replay" else "live", judge_extra)


def main() -> None:
    import uvicorn

    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="offline rule-based model; no network, no cost")
    ap.add_argument("--data", default="data/mstn")
    ap.add_argument("--runs-dir", default=None)
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--live-embed", action="store_true", help="real embeddings (default: hash embeddings so startup costs nothing)")
    ap.add_argument("--judge-extra", nargs="*", default=["openai:gpt-6-luna", "openai:gpt-6.1-terra"], help="extra judges so M2/M3 have a three-model panel")
    a = ap.parse_args()
    runs = a.runs_dir or ("runs/demo" if a.demo else "runs")
    uvicorn.run(create_app(make_backend(a.demo, a.data, runs, a.live_embed, a.judge_extra)), host="127.0.0.1", port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
