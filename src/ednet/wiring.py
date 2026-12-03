"""Compose the real system from ``.env`` and a scenario directory (or a fully offline fake).

Resource limits: a limit per task and a quota per user per day (``LIMIT_TASK_USD``, ``LIMIT_USER_DAY_USD``),
checked at the gateway. Cost accounting is persisted to ``runs/spend.json``; ``BUDGET_CAP_USD`` is an optional
operator ceiling for a whole deployment (unset = none).

Knowledge base: the seed entries in ``<data>/knowledge`` and the entries people add (``<runs>/knowledge``) are
indexed with the documents (kind ``knowledge``); a change re-indexes only that entry.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from .approval import ApprovalService
from .audit import AuditLog, SQLiteAuditStore
from .budget import SpendLedger, UsageLimits, UsageMeter
from .gateway import EmbeddingGateway, LLMGateway, RecordReplayCache, Session
from .identity import ROLE_AGENT, ROLE_SYSTEM, Principal
from .ingest import IngestedDoc, ingest_dir
from .knowledge import KnowledgeEntry, KnowledgeStore
from .analytics import TargetStore
from .llm import LLMClient
from .models import ModelRoles
from .ethics import has_disclosure
from .pack import Pack, load_pack
from .templates import TemplateStore
from .pii import NullMasker, PIIMasker, PIIVault, Person
from .retrieval import Retriever
from .tools import ToolRegistry, load_kpi

AGENT = Principal("agent", ROLE_AGENT)
SYSTEM = Principal("system", ROLE_SYSTEM)


def load_dotenv(path: str | Path = ".env") -> dict[str, str]:
    env: dict[str, str] = {}
    p = Path(path)
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, _, v = line.partition("=")
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


class PersistentLedger(SpendLedger):
    def __init__(self, cap_usd: float, path: str | Path) -> None:
        super().__init__(cap_usd=cap_usd)
        self._path = Path(path)
        if self._path.exists():
            data = json.loads(self._path.read_text())
            self._total = float(data.get("total", 0.0))
            self._by_label.update(data.get("by_label", {}))

    def record(self, model, input_tokens, output_tokens, label="default"):
        c = super().record(model, input_tokens, output_tokens, label)
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps({"total": self._total, "by_label": dict(self._by_label)}, indent=1))
        return c


@dataclass
class System:
    roles: ModelRoles
    llm: LLMClient
    registry: ToolRegistry
    approvals: ApprovalService
    audit: AuditLog
    ledger: SpendLedger
    docs: dict[str, IngestedDoc]
    retriever: Retriever
    kpi: object
    masker: PIIMasker
    facts: dict
    data_dir: Path
    cache: RecordReplayCache
    pack: Pack = None  # type: ignore[assignment]
    templates: TemplateStore = None  # type: ignore[assignment]
    knowledge: KnowledgeStore = None  # type: ignore[assignment]
    meter: UsageMeter = None  # type: ignore[assignment]
    kpi_targets: TargetStore = None  # type: ignore[assignment]


def _prime_vault(masker: PIIMasker, vault: PIIVault, facts: dict, docs: dict, data_dir: Path) -> None:
    """Assign PII tokens in a fixed order (directory by id, then documents by id, then transcripts by name).

    Token numbers otherwise depend on the order in which a process happens to meet each name, which would
    make recorded runs unreplayable from another process or after any change in call order."""
    for person in sorted(facts["people"], key=lambda p: p["id"]):
        vault.token_for("PERSON", person["name"])
    for doc_id in sorted(docs):
        masker.mask(docs[doc_id].text, vault)
    for f in sorted((data_dir / "inputs").glob("*.md")):
        masker.mask(f.read_text(encoding="utf-8").split("\n---\n", 1)[-1], vault)


def disclosure_guard(art) -> str | None:
    """Transparency: a document that came from the AI cannot be released once its disclosure marker has been removed."""
    if getattr(art, "requester", None) is not None and not has_disclosure(art.content):
        return "the AI-generated disclosure marker was removed; restore it before release"
    return None


def build_system(data_dir: str | Path = "data/mstn", runs_dir: str | Path = "runs", env_path: str | Path = ".env", offline_embed: bool = False, provider=None, pii: bool = True,
                 user_knowledge: bool = True) -> System:
    """``user_knowledge=False`` (experiments) indexes only the seed knowledge base, never entries people added in the UI."""
    env = {**load_dotenv(env_path), **{k: v for k, v in os.environ.items() if k.startswith(("MODEL_", "BUDGET_", "LIMIT_", "LLM_", "OPENAI_", "ANTHROPIC_"))}}
    for k in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        if env.get(k):
            os.environ[k] = env[k]  # the SDKs read the key from the process environment; it is never logged or printed
    data_dir, runs_dir = Path(data_dir), Path(runs_dir)
    runs_dir.mkdir(parents=True, exist_ok=True)
    facts = json.loads((data_dir / "facts.json").read_text(encoding="utf-8"))
    masker = PIIMasker(people=[Person(p["name"]) for p in facts["people"]]) if pii else NullMasker()  # pii=False only for the E3 ablation
    audit = AuditLog(SQLiteAuditStore(str(runs_dir / "audit.sqlite")))
    cap = env.get("BUDGET_CAP_USD", "")
    ledger = PersistentLedger(float(cap) if cap else float("inf"), runs_dir / "spend.json")
    meter = UsageMeter(UsageLimits.from_env(env))
    cache = RecordReplayCache(env.get("LLM_CACHE_MODE", "off"), runs_dir / "llm_cache.json")
    from .providers import default_router, openai_embedder

    gateway = LLMGateway(provider or default_router(), masker, ledger, audit, cache, max_retries=int(env.get("LLM_MAX_RETRIES", "4")), meter=meter)
    roles = ModelRoles.from_env(env)
    session = Session("main", PIIVault(ttl_seconds=24 * 3600))  # corpus-level vault: tokens stay consistent across docs and queries
    llm = LLMClient(gateway, session, AGENT, masker)

    docs, chunks = ingest_dir(data_dir / "corpus", masker)
    kb = KnowledgeStore(data_dir / "knowledge", runs_dir / "knowledge" if user_knowledge else None, audit)
    for e in kb.active():
        d, ch = kb.ingest(e, masker)
        docs[d.id] = d
        chunks.extend(ch)
    _prime_vault(masker, session.vault, facts, docs, data_dir)
    if offline_embed:
        from .retrieval import HashEmbedder

        embed = HashEmbedder()
    else:
        egw = EmbeddingGateway({"openai": openai_embedder()}, masker, ledger, audit, cache, meter=meter)

        def embed(texts: list[str]) -> list[list[float]]:
            return egw.embed(roles.embed.id, texts, session, SYSTEM, label="embed").vectors

    retriever = Retriever(chunks, embed)

    def reindex(entry: KnowledgeEntry | None, entry_id: str) -> None:
        if entry is None:  # deleted, rejected or waiting for review: out of the index
            docs.pop(entry_id, None)
            retriever.replace_doc(entry_id, [])
        else:
            d, ch = kb.ingest(entry, masker)
            docs[d.id] = d
            retriever.replace_doc(d.id, ch)

    kb.on_change = reindex
    return System(roles, llm, ToolRegistry(audit), ApprovalService(audit, release_guard=disclosure_guard), audit, ledger, docs, retriever, load_kpi(data_dir / "kpi.csv", facts), masker, facts, data_dir, cache, load_pack(data_dir),
                  TemplateStore(runs_dir / "templates.json"), kb, meter, TargetStore(runs_dir / "kpi_targets.json"))
