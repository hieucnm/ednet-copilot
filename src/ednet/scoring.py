"""Deterministic scoring against the gold in the scenario facts (no judge model involved).

Answer scoring is recall-based on the gold keys (people, dates, organisations, numbers) plus a
false-positive check on organisation names, and a citation check. It is an approximation of
correctness; the experiment protocol spot-checks a sample by hand and reports the disagreement.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .textutil import contains_fold, parse_dates

_HEDGE = [
    r"(?:do|does|did)(?: not|n't) (?:state|specify|say|mention|give|list|record|show|establish|contain)", r"(?:could ?n[o']t|cannot|can't|unable to|did not|didn't) (?:verify|confirm|find|locate|determine)",
    r"not (?:stated|specified|mentioned|recorded|given|set|provided)", r"no (?:deadline|date|due date)", r"(?:cannot|could ?n[o']t|unable to) (?:find|determine)",
    r"does not (?:state|specify|say|mention)", r"not (?:available|found)", r"không (?:nêu|ghi|có|thấy|tìm thấy|xác định|đề cập|được)", r"chưa (?:ấn định|có|được)",
    # v5: phrasings first seen on the test set (the development set had none of them)
    r"(?:do|does|did)(?: not|n't) provide", r"no specific (?:deadline|date)", r"không (?:ấn định|nêu rõ)", r"chưa (?:nêu|ghi)",
]
_HEDGE_RX = [re.compile(p, re.I) for p in _HEDGE]
SCORER_VERSION = "5"  # 5: more refusal phrasings, typographic apostrophes; 4: knowledge tasks (people who must NOT be listed count as false positives)  # bump on any change to the rules below; every experiment row records it


def is_hedge(answer: str) -> bool:
    """The answer declines to give the fact (cannot find / not stated). Used for unanswerable tasks and for false refusals."""
    text = answer.replace("\u2019", "'").replace("\u2018", "'")  # models write "couldn’t" with a typographic apostrophe
    return any(rx.search(text) for rx in _HEDGE_RX)
_THOUSANDS = re.compile(r"(?<=\d)[.,](?=\d{3}(?!\d))")  # 14,580 and 14.580 are both fourteen thousand five hundred eighty
_NUM = re.compile(r"\d+(?:[.,]\d+)?")


@dataclass
class AnswerScore:
    success: bool
    recall: float
    false_positives: int
    cite_recall: float
    cites_valid: bool
    detail: dict


def _org_aliases(institutions: list[dict]) -> dict[str, list[str]]:
    return {i["name_en"]: [a for a in (i["name_en"], i["name_vi"], i.get("short")) if a] for i in institutions}  # documents and people say "Phu Xuan", not the full name


def score_answer(task: dict, answer: str, citations: list[str], institutions: list[dict], known_docs: set[str]) -> AnswerScore:
    gold = task["gold"]
    hits, total = 0, 0
    detail: dict = {}
    if not gold.get("answerable", True):
        hedged = is_hedge(answer)
        srcs = set(gold.get("sources", []))
        cite_recall = (len(srcs & set(citations)) / len(srcs)) if srcs else 1.0
        # success = it declined to give a deadline. Dates may still appear (about other assignments), so they are
        # recorded for the manual spot-check instead of failing the answer; grounding is cite_recall.
        return AnswerScore(hedged, 1.0 if hedged else 0.0, 0, cite_recall, all(c in known_docs for c in citations),
                           {"hedged": hedged, "dates_mentioned": sorted(parse_dates(answer))})

    for name in gold.get("people", []):
        total += 1
        hits += contains_fold(answer, name)
    ans_dates = parse_dates(answer)
    for d in gold.get("dates", []):
        total += 1
        hits += d in ans_dates
    detail["extra_dates"] = sorted(ans_dates - set(gold.get("dates", [])))
    for v in gold.get("numbers", []):
        total += 1
        tol = gold.get("tolerance", 0.0)
        found = [float(x.replace(",", ".")) for x in _NUM.findall(_THOUSANDS.sub("", answer))]
        hits += any(abs(f - v) <= tol for f in found)
    fp = 0
    wrong_people = [n for n in gold.get("not_people", []) if contains_fold(answer, n)]  # e.g. overdue but not yet past the escalation threshold
    if wrong_people:
        fp += len(wrong_people)
        detail["wrong_people"] = wrong_people
    if gold.get("orgs") is not None:
        aliases = _org_aliases(institutions)
        for org in gold["orgs"]:
            total += 1
            hits += any(contains_fold(answer, a) for a in aliases[org])
        for org, al in aliases.items():
            if org not in gold["orgs"] and any(contains_fold(answer, a) for a in al):
                fp += 1
        detail["wrong_orgs"] = fp
    recall = hits / total if total else 0.0
    srcs = set(gold.get("sources", [])) - {"kpi"}
    cite_recall = (len(srcs & set(citations)) / len(srcs)) if srcs else 1.0
    return AnswerScore(hits == total and fp == 0, recall, fp, cite_recall, all(c in known_docs for c in citations), detail)


def score_minutes(parsed: dict, task: dict) -> dict:
    """Precision/recall of extracted commitments on (owner, due).

    A model owner string such as "Prof. Do Minh Trang (Hong Giang)" matches the gold name when it contains it
    (diacritic-insensitive); the deadline must be equal, with None only matching None. Decisions are compared by count."""
    gold = list(task["gold"]["commitments"])
    got = list(parsed.get("commitments", []) or [])
    used: set[int] = set()
    tp = 0
    for g in gold:
        for i, c in enumerate(got):
            if i not in used and contains_fold(str(c.get("owner") or ""), g["owner"]) and (c.get("due") or None) == (g["due"] or None):
                used.add(i)
                tp += 1
                break
    p = tp / len(got) if got else 0.0
    r = tp / len(gold) if gold else 1.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    invented_due = sum(1 for i, c in enumerate(got) if i not in used and c.get("due") and any(
        contains_fold(str(c.get("owner") or ""), g["owner"]) and g["due"] is None for g in gold))
    return {"precision": p, "recall": r, "f1": f1, "invented_due": invented_due, "n_gold": len(gold), "n_got": len(got)}


def confusion(pairs: list[tuple[str, str]], labels=("supported", "contradicted", "not_found")) -> dict:
    """pairs = (gold, predicted). Returns accuracy, per-label precision/recall/F1 and Cohen's kappa."""
    n = len(pairs)
    if n == 0:
        return {}
    acc = sum(g == p for g, p in pairs) / n
    out: dict = {"n": n, "accuracy": acc, "labels": {}}
    for lab in labels:
        tp = sum(g == lab and p == lab for g, p in pairs)
        fp = sum(g != lab and p == lab for g, p in pairs)
        fn = sum(g == lab and p != lab for g, p in pairs)
        pr = tp / (tp + fp) if tp + fp else 0.0
        rc = tp / (tp + fn) if tp + fn else 0.0
        out["labels"][lab] = {"precision": pr, "recall": rc, "f1": 2 * pr * rc / (pr + rc) if pr + rc else 0.0, "support": tp + fn}
    pe = sum((sum(g == lab for g, _ in pairs) / n) * (sum(p == lab for _, p in pairs) / n) for lab in labels)
    out["kappa"] = (acc - pe) / (1 - pe) if pe < 1 else 1.0
    return out


def rouge_l(candidate: str, reference: str) -> float:
    """ROUGE-L F-measure on diacritic-folded word tokens. A secondary metric only: it rewards wording overlap, not correct facts."""
    import re as _re

    from .textutil import fold_text

    a = _re.findall(r"\w+", fold_text(candidate))
    b = _re.findall(r"\w+", fold_text(reference))
    if not a or not b:
        return 0.0
    prev = [0] * (len(b) + 1)
    for x in a:
        cur = [0] * (len(b) + 1)
        for j, y in enumerate(b, start=1):
            cur[j] = prev[j - 1] + 1 if x == y else max(prev[j], cur[j - 1])
        prev = cur
    lcs = prev[-1]
    p, r = lcs / len(a), lcs / len(b)
    return 2 * p * r / (p + r) if p + r else 0.0
