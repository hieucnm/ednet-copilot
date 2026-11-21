"""Shared offline test scaffolding: scripted providers and a fully wired environment."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass

from ednet.approval import ApprovalService
from ednet.audit import AuditLog
from ednet.budget import SpendLedger
from ednet.gateway import LLMGateway, LLMRequest, LLMResponse, Session
from ednet.identity import ROLE_AGENT, ROLE_COORDINATOR, ROLE_NETWORK_ADMIN, ROLE_REVIEWER, Principal
from ednet.ingest import ingest_text
from ednet.llm import LLMClient
from ednet.models import parse_spec
from ednet.pii import PIIMasker, PIIVault, Person
from ednet.retrieval import HashEmbedder, Retriever
from ednet.scenario import Scenario, generate, write_scenario
from ednet.textutil import fold_text, normalize_ws, parse_dates
from ednet.tools import ToolContext, ToolRegistry, load_kpi

AGENT = Principal("agent", ROLE_AGENT)
ADMIN = Principal("admin-1", ROLE_NETWORK_ADMIN)
REVIEWER = Principal("rev-1", ROLE_REVIEWER)

JUDGE_A = parse_spec("anthropic:claude-haiku-5-5")
JUDGE_B = parse_spec("openai:gpt-6-luna")
JUDGE_C = parse_spec("openai:gpt-6.1-terra")


class ScriptedProvider:
    """Routes by model id; each handler maps an LLMRequest to text. Records every call."""

    def __init__(self, handlers: dict[str, object] | None = None, default=None):
        self.handlers = handlers or {}
        self.default = default
        self.calls: list[LLMRequest] = []

    def __call__(self, req: LLMRequest) -> LLMResponse:
        self.calls.append(req)
        h = self.handlers.get(req.model, self.default)
        text = h(req) if callable(h) else str(h)
        return LLMResponse(text, input_tokens=len(req.user) // 3 + 50, output_tokens=len(text) // 3 + 10)


def oracle_judge(req: LLMRequest) -> str:
    """Judges claims from the SOURCES text itself: needs the person token and every date on one line."""
    sources = req.user.split("CLAIMS:")[0]
    claims = re.findall(r"^(\d+)\. (.*)$", req.user.split("CLAIMS:")[1], flags=re.M)
    lines = [ln for ln in sources.split("\n") if ln.strip()]
    out = []
    for num, claim in claims:
        names = re.findall(r"<PERSON_\d+>", claim)
        dates = parse_dates(claim)
        label, quote = "not_found", ""
        for ln in lines:
            if names and not all(n in ln for n in names):
                continue
            ldates = parse_dates(ln)
            if dates and dates <= ldates:
                label, quote = "supported", ln.strip()
                break
            if dates and ldates and not (dates & ldates):
                label, quote = "contradicted", ln.strip()
        out.append({"id": int(num), "label": label, "evidence_quote": quote, "reason": "oracle"})
    return json.dumps(out)


@dataclass
class Env:
    sc: Scenario
    provider: ScriptedProvider
    gateway: LLMGateway
    audit: AuditLog
    ledger: SpendLedger
    masker: PIIMasker
    session: Session
    llm: LLMClient
    approvals: ApprovalService
    registry: ToolRegistry
    docs: dict
    retriever: Retriever
    kpi: object


def build_env(tmp_path, handlers=None, default=None, user: Principal | None = None) -> Env:
    sc = generate(7)
    write_scenario(sc, tmp_path)
    masker = PIIMasker(people=[Person(p.name) for p in sc.people])
    docs, chunks = {}, []
    for d in sc.docs:
        if d.kind == "transcript":
            continue
        doc, ch = ingest_text(f"---\n{json.dumps({'id': d.id, 'kind': d.kind, 'title': d.title, 'lang': d.lang, 'date': d.date, 'scope': d.scope})}\n---\n{d.text}", d.id, masker)
        docs[doc.id] = doc
        chunks.extend(ch)
    retriever = Retriever(chunks, HashEmbedder())
    retriever.build_vectors()
    audit = AuditLog()
    ledger = SpendLedger(cap_usd=5.0)
    provider = ScriptedProvider(handlers, default)
    gateway = LLMGateway(provider, masker, ledger, audit)
    session = Session("s1", PIIVault())
    llm = LLMClient(gateway, session, AGENT, masker)
    return Env(sc, provider, gateway, audit, ledger, masker, session, llm, ApprovalService(audit), ToolRegistry(audit), docs, retriever, load_kpi(tmp_path / "kpi.csv"))


def tool_ctx(env: Env, requester: Principal) -> ToolContext:
    return ToolContext(requester=requester, docs=env.docs, retriever=env.retriever, kpi=env.kpi, approvals=env.approvals)
