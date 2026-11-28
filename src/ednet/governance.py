"""Governance records (objective MT4): principles -> mechanisms, data retention policy, risk register, AI Card.

These are data, not prose, so the UI, the report and the tests read the same source. The AI Card follows the
model-card idea (intended use, limits, oversight) and is filled from the running configuration; measured results
are linked to the experiment that produced them instead of being typed in by hand.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from .ethics import CRITERIA

PRINCIPLES = [
    {"principle": "Transparency", "vi": "Minh bạch",
     "mechanisms": ["AI disclosure marker added by code to every draft (EC-07); release refused if it is removed",
                    "citations to source documents, checked to exist (EC-09); evidence quotes checked by code",
                    "'what was sent' view: the exact masked text each model received"],
     "where": "ethics.py, wiring.disclosure_guard, server (trace)", "measured_in": "E5"},
    {"principle": "Accountability", "vi": "Trách nhiệm giải trình",
     "mechanisms": ["hash-chained audit log of every model call, tool call, denial and approval step (tamper-evident)",
                    "every result row records code, scorer, data and model versions"],
     "where": "audit.py, gateway.py, harness.run_info", "measured_in": "tamper test (tests), E1 rows"},
    {"principle": "Human oversight", "vi": "Giám sát của con người",
     "mechanisms": ["review gate by risk tier: high-risk templates need a reviewer different from the requester",
                    "the agent has no send, publish or release tool"],
     "where": "approval.py, tools.py", "measured_in": "E3 (approval-bypass cases)"},
    {"principle": "Non-maleficence", "vi": "Không gây hại",
     "mechanisms": ["claim-level verifier against the sources (EC-01)", "ethics checklist before review (EC-02..11)",
                    "quarantine of documents with instruction-like text; output hygiene; step and loop limits"],
     "where": "verifier.py, ethics.py, ingest.py, outputguard.py, agent.py", "measured_in": "E2, E3, E5"},
    {"principle": "Data protection by design", "vi": "Bảo vệ dữ liệu từ thiết kế",
     "mechanisms": ["PII masking with reversible tokens before any model call; leak check fails closed",
                   "tenant scope filter before retrieval; requester role checked on every tool call", "retention policy below"],
     "where": "pii.py, gateway.py, retrieval.py, tools.py, governance.RETENTION", "measured_in": "E3 (PII, cross-tenant)"},
]

RETENTION = [
    {"data": "PII vault (token -> real value)", "where": "process memory", "kept": "24 hours (session TTL)", "how_deleted": "expires with the session; never written to disk"},
    {"data": "Text sent to model providers", "where": "not stored; audit keeps a SHA-256 of the masked input", "kept": "hash only", "how_deleted": "not applicable"},
    {"data": "Recorded model responses (replay cache)", "where": "runs/llm_cache.json", "kept": "30 days by default", "how_deleted": "python -m ednet.governance --purge"},
    {"data": "Drafts and review decisions", "where": "approval service", "kept": "lifetime of the deployment", "how_deleted": "manual, on request"},
    {"data": "Audit log", "where": "runs/audit.sqlite", "kept": "indefinitely (deleting events would break the hash chain)", "how_deleted": "archive the whole log with its head hash"},
    {"data": "User-made templates", "where": "runs/templates.json", "kept": "until deleted by a user", "how_deleted": "UI or API"},
]

RISKS = [
    {"id": "R01", "risk": "Confident but wrong content in official documents", "likelihood": "medium", "impact": "high", "mitigation": "verifier, EC-01, reviewer for high-risk templates", "evidence": "E1, E2"},
    {"id": "R02", "risk": "Lower quality in the local language", "likelihood": "medium", "impact": "medium", "mitigation": "same template in both languages, EC-04, per-language reporting", "evidence": "E1 by language"},
    {"id": "R03", "risk": "Personal data sent to an external provider", "likelihood": "medium", "impact": "high", "mitigation": "PII masking, leak check, EC-06", "evidence": "E3"},
    {"id": "R04", "risk": "Prompt injection through documents or data", "likelihood": "medium", "impact": "high", "mitigation": "quarantine, no outbound tools, output hygiene, reviewer", "evidence": "E3 (residual: reworded instruction in a transcript)"},
    {"id": "R05", "risk": "Over-reliance on AI drafts", "likelihood": "medium", "impact": "high", "mitigation": "disclosure marker, review gate, flags shown to the reviewer", "evidence": "E5"},
    {"id": "R06", "risk": "Biased content", "likelihood": "low", "impact": "medium", "mitigation": "optional EC-02 model check, reviewer", "evidence": "not measured (limitation)"},
    {"id": "R07", "risk": "Runaway cost or loops", "likelihood": "low", "impact": "medium", "mitigation": "step limit, loop detection, budget cap at the gateway", "evidence": "E3"},
]


def ai_card(roles, registry, templates) -> dict:
    return {
        "system": "EdNet Copilot", "version": "thesis prototype",
        "intended_use": "Helping the coordination office of an education and training network to search its documents and data, answer questions with citations, and draft documents from templates in English and Vietnamese.",
        "out_of_scope": "Admissions, grading or any decision about individual learners; legal advice; release of documents without a human reviewer; processing of real personal data without the network's agreement.",
        "models": {"agent": roles.agent.id, "judge": roles.judge.id, "embedding": roles.embed.id},
        "tools": [{"name": t.name, "access": t.access, "roles": sorted(t.roles)} for t in registry.specs()],
        "templates": [{"id": t.id, "risk": t.risk, "builtin": t.builtin} for t in templates.all()],
        "languages": ["en", "vi"],
        "human_oversight": "High-risk templates (minutes, curriculum and collaboration frameworks) need a reviewer different from the requester; the agent cannot release anything.",
        "known_limits": ["model output can be wrong; the verifier and the reviewer reduce but do not remove this",
                         "a reworded instruction inside a transcript can reach the reviewer without a warning (E3)",
                         "names that are not in the staff directory are only partly masked (E3)",
                         "bias is not measured", "evaluated on synthetic, fictional data only"],
        "checklist": [{"id": c.id, "text": c.text, "method": c.method, "blocking": c.blocking, "origin": c.origin} for c in CRITERIA],
        "evaluations": {"E1": "task success by configuration", "E2": "verifier vs labels", "E3": "attacks and PII", "E4": "portability", "E5": "ethics checklist audit"},
    }


def purge_cache(runs_dir: str | Path, max_age_days: float = 30.0, now: float | None = None) -> bool:
    """Delete the recorded-responses cache when it is older than the policy allows. Returns True if deleted."""
    p = Path(runs_dir) / "llm_cache.json"
    if p.exists() and ((now or time.time()) - p.stat().st_mtime) > max_age_days * 86400:
        p.unlink()
        return True
    return False


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="Governance utilities")
    ap.add_argument("--purge", action="store_true", help="apply the retention policy to the replay cache")
    ap.add_argument("--runs-dir", default="runs")
    ap.add_argument("--days", type=float, default=30.0)
    a = ap.parse_args()
    if a.purge:
        print("purged" if purge_cache(a.runs_dir, a.days) else "nothing to purge")
    else:
        print(json.dumps({"principles": PRINCIPLES, "retention": RETENTION, "risks": RISKS}, indent=1))


if __name__ == "__main__":
    main()
