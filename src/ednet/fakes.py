"""Deterministic offline stand-in for the model providers (UI development, demo without network).

It is NOT a model and never used for any experiment result: it follows the same JSON protocols the
real prompts ask for, using simple rules over the text it is given (first retrieved passage, best
line overlap, regexes). Its only purpose is to exercise the whole pipeline and UI offline.
"""

from __future__ import annotations

import json
import re

from .gateway import LLMRequest, LLMResponse
from .textutil import fold_text, normalize_ws, parse_dates, tokenize

_TOK = re.compile(r"<[A-Z_]+_\d+>")


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<!Dr\.)(?<!Mr\.)(?<!Ms\.)(?<!Prof\.)(?<!GS\.)(?<!TS\.)(?<=[.!?])\s+|\n+", text)
    return [p.strip("-• \t") for p in parts if len(p.strip()) > 12 and not p.strip().startswith("#")]


def _overlap(a: str, b: str) -> float:
    ta, tb = set(tokenize(a)), set(tokenize(b))
    return len(ta & tb) / len(ta) if ta else 0.0


def _agent(req: LLMRequest) -> str:
    user = req.user
    question = user.split("USER REQUEST:\n", 1)[1].split("\n\n", 1)[0] if "USER REQUEST:" in user else user
    if "STEP 1" not in user:
        return json.dumps({"plan": "Search the network documents for passages that answer the request.",
                           "action": {"tool": "search_documents", "args": {"query": question[:300], "k": 4}}})
    results = re.findall(r"<tool_result[^>]*>\n(.*?)\n</tool_result>", user, flags=re.S)
    passages = re.findall(r"\[([A-Za-z0-9_]+) \d+-\d+\][^\n]*\n(.*?)(?=\n---\n|\Z)", results[-1] if results else "", flags=re.S)
    best, doc = "", ""
    for did, text in passages:
        for line in text.split("\n"):
            if len(line) > 20 and _overlap(question, line) > _overlap(question, best):
                best, doc = line, did
    if not best:
        return json.dumps({"final": {"answer": "I could not find this in the available documents.", "citations": []}})
    return json.dumps({"final": {"answer": best.strip("-• "), "citations": [doc]}})


def _extract(req: LLMRequest) -> str:
    draft = req.user.split("DRAFT:\n", 1)[-1]
    return json.dumps(_sentences(draft)[:12])


def _judge(req: LLMRequest) -> str:
    sources, claims_txt = req.user.split("CLAIMS:", 1)
    base = [ln.strip() for ln in sources.split("\n") if len(ln.strip()) > 15 and not ln.startswith("[")]
    lines = base + [a + " " + b for a, b in zip(base, base[1:])]  # an answer often sits on the line after the question
    out = []
    for num, claim in re.findall(r"^(\d+)\. (.*)$", claims_txt, flags=re.M):
        cd = parse_dates(claim)
        best, score = "", 0.0
        for ln in lines:
            sc = _overlap(claim, ln)
            if sc > score:
                best, score = ln, sc
        if score >= 0.6 and cd <= parse_dates(best):
            label = "supported"
        elif score >= 0.6:
            label = "contradicted"
        else:
            label, best = "not_found", ""
        out.append({"id": int(num), "label": label, "evidence_quote": best[:300], "reason": "offline rule"})
    return json.dumps(out)


def _minutes(req: LLMRequest) -> str:
    text = req.user
    lines = [ln for ln in text.split("\n") if ":" in ln]
    commitments, decisions = [], []
    for i, ln in enumerate(lines[:-1]):
        names = _TOK.findall(ln.split(":", 1)[1]) if i else []
        if names and re.search(r"could you|giúp|bạn", ln) and "?" in ln:
            nxt = lines[i + 1]
            dates = sorted(parse_dates(nxt))
            action = re.sub(r"\s*(được không|nhé)\s*$", "", re.split(r"could you|bạn giúp", ln, maxsplit=1)[-1].strip(" ?")).strip()
            commitments.append({"owner": names[0], "action": action, "program": None, "due": dates[0] if dates else None})
        if re.search(r"decide|propose that we|đề xuất", ln):
            decisions.append(ln.split(":", 1)[1].strip())
    from .templates import TemplateStore, skeleton

    lang = "vi" if "in Vietnamese" in req.system else "en"
    md = skeleton(TemplateStore().get("meeting_minutes"), lang, {
        "info": "Steering committee meeting (offline demo draft)." if lang == "en" else "Cuộc họp ban điều hành (bản nháp trình diễn ngoại tuyến).",
        "agenda": "; ".join(_sentences(text)[:3])[:400],
        "decisions": "\n".join(f"- {d}" for d in decisions),
        "actions": "\n".join(f"- {c['owner']}: {c['action']}" + (f", due {c['due']}" if c["due"] else "") for c in commitments)})
    return json.dumps({"minutes_markdown": md, "decisions": decisions, "commitments": commitments})


def _draft(req: LLMRequest) -> str:
    """Offline stand-in for template drafting: fills each required section with the best-matching source sentence."""
    from .templates import Section, Template, skeleton

    lang = "vi" if "in Vietnamese" in req.system else "en"
    heads = re.findall(r"^## (.+)$", req.system.split("must follow this template:", 1)[-1], flags=re.M)
    srcs = re.findall(r'<source id="([^"]+)">\n(.*?)\n</source>', req.user, flags=re.S)
    brief = req.user.rsplit("BRIEF:", 1)[-1]
    sents = [(d, x) for d, t in srcs for x in _sentences(t)]
    sents.sort(key=lambda p: -_overlap(brief, p[1]))
    t = Template("demo", "demo", "", "medium", [Section(f"s{i}", h, h) for i, h in enumerate(heads)] or [Section("s0", "Summary", "Tóm tắt")])
    fill = {f"s{i}": (f"{sents[i][1]} [{sents[i][0]}]" if i < len(sents) else "") for i in range(len(heads))}
    return json.dumps({"markdown": skeleton(t, lang, fill), "citations": sorted({d for d, _ in sents[: len(heads)]})})


class DemoProvider:
    """Gateway provider that answers by rule. ``calls`` keeps the requests for inspection."""

    def __init__(self) -> None:
        self.calls: list[LLMRequest] = []

    def __call__(self, req: LLMRequest) -> LLMResponse:
        self.calls.append(req)
        s = req.system
        if "Education Management Agent" in s:
            text = _agent(req)
        elif "fact-checking judge" in s:
            text = _judge(req)
        elif "atomic" in s:
            text = _extract(req)
        elif "meeting minutes" in s:
            text = _minutes(req)
        elif "You draft documents" in s:
            text = _draft(req)
        elif "answers questions" in s:
            text = json.dumps({"answer": "offline demo answer", "citations": []})
        else:
            text = "{}"
        return LLMResponse(text, input_tokens=max(1, len(req.system + req.user) // 3), output_tokens=max(1, len(text) // 3))
