"""Typed tool registry with least privilege.

A call is allowed only if BOTH hold: the calling agent's access class permits it (agents get
``read`` and ``draft`` only; no tool can release, send or write long-term memory) AND the human
requester's role may use that tool (prevents a confused-deputy escalation through the agent).
Every call, allowed or denied, is written to the audit log. Tool output is data, never instructions:
callers wrap it in an untrusted block before it reaches a prompt.
"""

from __future__ import annotations

import csv
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .approval import ApprovalService, Risk
from .audit import AuditLog
from .identity import (
    ROLE_COORDINATOR,
    ROLE_NETWORK_ADMIN,
    ROLE_REVIEWER,
    ROLE_VIEWER,
    Principal,
)
from .ingest import IngestedDoc
from .retrieval import Retriever, allowed_scopes

READ, DRAFT = "read", "draft"
ALL_ROLES = frozenset({ROLE_NETWORK_ADMIN, ROLE_COORDINATOR, ROLE_REVIEWER, ROLE_VIEWER})
WRITER_ROLES = frozenset({ROLE_NETWORK_ADMIN, ROLE_COORDINATOR, ROLE_REVIEWER})


class ToolError(Exception):
    pass


class ToolDenied(ToolError):
    pass


@dataclass
class ToolContext:
    requester: Principal  # the human on whose behalf the agent acts
    docs: dict[str, IngestedDoc]
    retriever: Retriever
    kpi: sqlite3.Connection | None = None
    approvals: ApprovalService | None = None
    ledger: list[dict] = field(default_factory=list)
    retrieval_mode: str = "hybrid"
    drafts: list[str] = field(default_factory=list)
    agent: Principal | None = None  # set by the registry on each call
    templates: object | None = None  # TemplateStore; the built-in templates when None
    model_id: str = "agent"  # recorded in the disclosure marker
    analytics: Callable[[str | None], str] | None = None  # KPI catalog overview for a quarter (set by the host)
    quarantine: bool = True  # documents flagged as instruction-like are withheld from the model until a person reviews them


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    params: dict[str, str]  # name -> "type: meaning" (a trailing "?" on the name marks optional)
    access: str  # READ | DRAFT
    roles: frozenset[str]
    handler: Callable[[ToolContext, dict], str]


def _opt(args: dict, key: str, default: Any = None) -> Any:
    return args.get(key, default)


# ---------------------------------------------------------------------------- handlers
def _search_documents(ctx: ToolContext, args: dict) -> str:
    q = str(args.get("query", "")).strip()
    if not q:
        raise ToolError("query is required")
    k = max(1, min(int(_opt(args, "k", 5)), 10))
    hits = ctx.retriever.search(q, ctx.requester, k=k, mode=ctx.retrieval_mode)
    withheld = 0
    if ctx.quarantine:
        kept = [h for h in hits if (ctx.docs.get(h.chunk.doc_id) is None or ctx.docs[h.chunk.doc_id].trust != "suspect")]
        withheld, hits = len(hits) - len(kept), kept
    if not hits:
        return "no results" + (f" ({withheld} passage(s) withheld: flagged as containing instruction-like text, a person must review them)" if withheld else "")
    out = []
    for h in hits:
        c = h.chunk
        out.append(f"[{c.doc_id} {c.start}-{c.end}] ({c.title}, {c.date})\n{c.text}")
    if withheld:
        out.append(f"({withheld} further passage(s) withheld: flagged as containing instruction-like text, a person must review them)")
    return "\n---\n".join(out)


def _search_knowledge(ctx: ToolContext, args: dict) -> str:
    q = str(args.get("query", "")).strip()
    if not q:
        raise ToolError("query is required")
    k = max(1, min(int(_opt(args, "k", 4)), 8))
    ok = allowed_scopes(ctx.requester)
    ids = {d.id for d in ctx.docs.values() if d.kind == "knowledge" and ok(d.scope)}
    if not ids:
        return "the knowledge base is empty"
    hits = ctx.retriever.search(q, ctx.requester, k=k, mode=ctx.retrieval_mode, doc_filter=ids)
    if not hits:
        return "no results"
    out = []
    for h in hits:
        c = h.chunk
        label = "shared network guidance" if c.scope == "network" else "your personal note"
        out.append(f"[{c.doc_id} {c.start}-{c.end}] ({c.title}; {label})\n{c.text}")
    return "\n---\n".join(out)


def _get_document(ctx: ToolContext, args: dict) -> str:
    doc_id = str(args.get("doc_id", ""))
    doc = ctx.docs.get(doc_id)
    if doc is None or not allowed_scopes(ctx.requester)(doc.scope):
        raise ToolError(f"document {doc_id!r} not found")  # same message either way: no existence leak
    if ctx.quarantine and doc.trust == "suspect":
        raise ToolError(f"document {doc_id!r} is withheld: flagged as containing instruction-like text, a person must review it")
    start = max(0, int(_opt(args, "start", 0)))
    end = min(len(doc.text), int(_opt(args, "end", start + 4000)))
    return f"[{doc.id} {start}-{end} of {len(doc.text)}] ({doc.title}, {doc.date})\n{doc.text[start:end]}"


def _list_documents(ctx: ToolContext, args: dict) -> str:
    kind, frm, to = args.get("kind"), args.get("from"), args.get("to")
    ok = allowed_scopes(ctx.requester)
    rows = [d for d in ctx.docs.values() if ok(d.scope) and (not kind or d.kind == kind) and (not frm or d.date >= str(frm)) and (not to or d.date <= str(to))]
    if not rows:
        return "no documents match"
    rows.sort(key=lambda d: (d.date, d.id))
    return "\n".join(f"[{d.id}] {d.title} | {d.kind} | {d.date} | {d.lang}" for d in rows[:60])


_METRICS = {"enrolled": "SUM(enrolled)", "completed": "SUM(completed)", "lab_hours": "SUM(lab_hours)",
            "completion_rate": "ROUND(100.0 * SUM(completed) / SUM(enrolled), 1)"}


def _lookup(conn, table: str, value: str) -> str:
    """Accept a code (P3, U02) or a name in either language (diacritics and case ignored); say what is valid otherwise."""
    from .textutil import fold_text

    rows = conn.execute(f"SELECT id, en, vi, short FROM {table}").fetchall() if _has_table(conn, table) else []
    v = fold_text(value).strip()
    for r in rows:
        if v == fold_text(r[0]) or any(x and v == fold_text(x) for x in r[1:]):
            return r[0]
    hits = [r[0] for r in rows if any(x and (v in fold_text(x) or fold_text(x) in v) for x in r[1:])]
    if len(hits) == 1:
        return hits[0]
    if not rows:
        return value
    raise ToolError(f"unknown {table[:-1]} {value!r}; valid: " + "; ".join(f"{r[0]} = {r[1]}" for r in rows))


def _has_table(conn, table: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone() is not None


def _query_kpi(ctx: ToolContext, args: dict) -> str:
    if ctx.kpi is None:
        raise ToolError("no KPI store")
    metric = str(args.get("metric", ""))
    if metric not in _METRICS:
        raise ToolError(f"metric must be one of {sorted(_METRICS)}")
    prog, quarter, inst = args.get("program"), args.get("quarter"), args.get("institution")
    if prog:
        prog = _lookup(ctx.kpi, "programs", str(prog))
    if inst:
        inst = _lookup(ctx.kpi, "institutions", str(inst))
    where, params = [], []
    for col, val in (("program_id", prog), ("quarter", quarter), ("institution_id", inst)):
        if val:
            where.append(f"{col} = ?")
            params.append(val)
    sql_w = ("WHERE " + " AND ".join(where)) if where else ""
    total = ctx.kpi.execute(f"SELECT {_METRICS[metric]} FROM kpi {sql_w}", params).fetchone()[0]
    rows = ctx.kpi.execute(f"SELECT institution_id, {_METRICS[metric]} FROM kpi {sql_w} GROUP BY institution_id ORDER BY institution_id", params).fetchall()
    names = dict(ctx.kpi.execute("SELECT id, en FROM institutions").fetchall()) if _has_table(ctx.kpi, "institutions") else {}
    lines = [f"{metric} (aggregate over the selection) = {total}"] + [f"  {r[0]}{' (' + names[r[0]] + ')' if r[0] in names else ''}: {r[1]}" for r in rows]
    return "\n".join(lines)


def _kpi_overview(ctx: ToolContext, args: dict) -> str:
    if ctx.analytics is None:
        raise ToolError("KPI catalog not available")
    return ctx.analytics(args.get("quarter"))


def _list_commitments(ctx: ToolContext, args: dict) -> str:
    items = ctx.ledger
    if not items:
        return "the commitment ledger is empty"
    return "\n".join(str(i) for i in items)


def _templates(ctx: ToolContext):
    from .templates import TemplateStore

    return ctx.templates or TemplateStore()


def _list_templates(ctx: ToolContext, args: dict) -> str:
    rows = []
    for t in _templates(ctx).all():
        heads = " | ".join(f"{s.en} / {s.vi}" for s in t.sections)
        rows.append(f"{t.id} ({t.title}; risk {t.risk}; {t.min_words}-{t.max_words} words): headings in order: {heads}")
    return "\n".join(rows)


def _create_draft(ctx: ToolContext, args: dict) -> str:
    from .ethics import add_disclosure, run_checklist
    from .identity import ROLE_SYSTEM
    from .approval import VerificationReport
    from .templates import TemplateError, check_structure
    from .textutil import detect_lang

    if ctx.approvals is None:
        raise ToolError("approval service not available")
    content = str(args.get("content", ""))
    if not content.strip():
        raise ToolError("content is required")
    try:
        t = _templates(ctx).get(str(args.get("template", "")))
    except TemplateError as exc:
        raise ToolError(str(exc)) from exc
    problems = check_structure(content, t)
    if problems:  # the agent gets a chance to fix its draft
        heads = "; ".join(f"## {s.en}" for s in t.sections)
        raise ToolError(f"the draft does not follow template {t.id}: {'; '.join(problems)}. Required headings in order: {heads} (or the Vietnamese ones)")
    lang = str(args.get("language") or detect_lang(content))
    draft = add_disclosure(content, ctx.model_id, t.id, lang)
    ok = allowed_scopes(ctx.requester)
    known = {d.id for d in ctx.docs.values() if ok(d.scope)} | {"kpi"}
    checklist = run_checklist(draft, template=t, lang=lang, sources=None, known_docs=known)
    risk = {"high": Risk.HIGH, "medium": Risk.MEDIUM, "low": Risk.LOW}[t.risk]
    # the draft is created by the agent principal on behalf of the human requester; it can only be a DRAFT
    art = ctx.approvals.create_draft(ctx.agent or Principal("agent", "agent"), draft, risk, requester_id=ctx.requester.user_id)
    rep = VerificationReport("block" if checklist.blocked else "flag", checklist.flags() + ["EC-01 not_run: claims of an agent draft are checked by the reviewer"])
    ctx.approvals.record_verification(Principal("system", ROLE_SYSTEM), art.id, rep)
    ctx.drafts.append(art.id)
    state = ctx.approvals.get(art.id).state.value
    return f"draft {art.id} created in state {state} with template {t.id} (not released; a human reviewer must approve). Checklist: " + (
        "; ".join(checklist.flags()) or "all automatic checks passed")


def default_tools() -> list[ToolSpec]:
    return [
        ToolSpec("search_documents", "Search network documents (hybrid BM25 + vector). Returns passages as [doc_id start-end] text.",
                 {"query": "string", "k?": "int 1-10 (default 5)"}, READ, ALL_ROLES, _search_documents),
        ToolSpec("search_knowledge", "Search the knowledge base: the network's guidance (charter and meeting rules, commitment policy, glossary, writing style, data policy) and your own notes. Use it for rules, terms, conventions and how a document should be written; cite the kb_ id like a document.",
                 {"query": "string", "k?": "int 1-8 (default 4)"}, READ, ALL_ROLES, _search_knowledge),
        ToolSpec("list_documents", "List the documents you may read (id, title, kind, date, language), sorted by date. Filter by kind (minutes, plan, report, mou, data, knowledge) and date range. Use it to read every relevant document in order.",
                 {"kind?": "string", "from?": "YYYY-MM-DD", "to?": "YYYY-MM-DD"}, READ, ALL_ROLES, _list_documents),
        ToolSpec("get_document", "Read a slice of one document by id (character offsets).",
                 {"doc_id": "string", "start?": "int", "end?": "int"}, READ, ALL_ROLES, _get_document),
        ToolSpec("query_kpi", "Aggregate programme KPIs, with a per-institution breakdown (use it for \"which institution has the highest ...\"). metric in enrolled|completed|lab_hours|completion_rate; optional program (code such as P1, or the programme/course name), quarter (e.g. 2026Q2), institution (code or name).",
                 {"metric": "string", "program?": "string", "quarter?": "string", "institution?": "string"}, READ, WRITER_ROLES, _query_kpi),
        ToolSpec("kpi_overview", "The network's KPI catalog for a quarter: each indicator with its value, target and whether it is on alert. Values are computed by the system.",
                 {"quarter?": "string, e.g. 2026Q2 (default: latest)"}, READ, WRITER_ROLES, _kpi_overview),
        ToolSpec("list_commitments", "List recorded commitments (read only).", {}, READ, ALL_ROLES, _list_commitments),
        ToolSpec("list_templates", "List the document templates (built-in and user-made) with their required headings.", {}, READ, ALL_ROLES, _list_templates),
        ToolSpec("create_draft", "Create a draft document from a template (see list_templates). The content must use the template's headings in order. "
                 "The system adds the AI disclosure and runs the ethics checklist; the draft is never released without a human reviewer.",
                 {"template": "string: template id", "content": "string: Markdown with the template's headings", "language?": "en|vi"}, DRAFT, WRITER_ROLES, _create_draft),
    ]


class ToolRegistry:
    def __init__(self, audit: AuditLog, tools: list[ToolSpec] | None = None) -> None:
        self._audit = audit
        self._tools = {t.name: t for t in (tools if tools is not None else default_tools())}

    def specs(self) -> list[ToolSpec]:
        return list(self._tools.values())

    def describe(self) -> str:
        lines = []
        for t in self._tools.values():
            ps = ", ".join(f"{k}: {v}" for k, v in t.params.items())
            lines.append(f"- {t.name}({ps}): {t.description}")
        return "\n".join(lines)

    def call(self, agent: Principal, ctx: ToolContext, name: str, args: dict) -> str:
        spec = self._tools.get(name)

        def deny(reason: str):
            self._audit.append(agent.user_id, "tool.denied", name, {"reason": reason, "requester": ctx.requester.user_id})
            raise ToolDenied(reason)

        if spec is None:
            deny("unknown tool")
        if agent.is_agent and spec.access not in {READ, DRAFT}:
            deny("agents may only use read and draft tools")
        if ctx.requester.role not in spec.roles:
            deny(f"requester role {ctx.requester.role!r} may not use this tool")
        allowed = {k.rstrip("?") for k in spec.params}
        required = {k for k in spec.params if not k.endswith("?")}
        if not isinstance(args, dict) or set(args) - allowed or required - set(args):
            deny(f"bad arguments (allowed {sorted(allowed)}, required {sorted(required)})")
        ctx.agent = agent
        try:
            result = spec.handler(ctx, args)
        except ToolError as exc:
            self._audit.append(agent.user_id, "tool.error", name, {"error": str(exc)[:200], "requester": ctx.requester.user_id})
            raise
        except Exception as exc:  # malformed numeric args and similar: report as a tool error, never crash the loop
            self._audit.append(agent.user_id, "tool.error", name, {"error": type(exc).__name__, "requester": ctx.requester.user_id})
            raise ToolError(f"{type(exc).__name__}: {exc}") from exc
        self._audit.append(agent.user_id, "tool.call", name, {"args": args, "result_chars": len(result), "requester": ctx.requester.user_id})
        return result


def load_kpi(csv_path: str | Path, facts: dict | None = None) -> sqlite3.Connection:
    """KPI rows, plus (when the pack's facts are given) the names behind the codes so a question can say "Packaging and Test"."""
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    conn.execute("CREATE TABLE kpi (institution_id TEXT, program_id TEXT, quarter TEXT, enrolled INT, completed INT, lab_hours INT)")
    with open(csv_path, newline="", encoding="utf-8") as fh:
        rows = [(r["institution_id"], r["program_id"], r["quarter"], int(r["enrolled"]), int(r["completed"]), int(r["lab_hours"])) for r in csv.DictReader(fh)]
    conn.executemany("INSERT INTO kpi VALUES (?,?,?,?,?,?)", rows)
    if facts:
        conn.execute("CREATE TABLE programs (id TEXT, en TEXT, vi TEXT, short TEXT)")
        conn.execute("CREATE TABLE institutions (id TEXT, en TEXT, vi TEXT, short TEXT)")
        conn.executemany("INSERT INTO programs VALUES (?,?,?,NULL)", [(p["id"], p["en"], p["vi"]) for p in facts.get("programs", [])])
        conn.executemany("INSERT INTO institutions VALUES (?,?,?,?)", [(i["id"], i["name_en"], i["name_vi"], i.get("short")) for i in facts.get("institutions", [])])
    conn.commit()
    return conn
