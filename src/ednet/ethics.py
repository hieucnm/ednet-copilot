"""Ethics-by-design gate (objective MT4): disclosure marker and the automatic ethics checklist.

Every draft goes through ``run_checklist`` before it may enter the review queue. Blocking failures stop the draft
(state BLOCKED); warnings are shown to the reviewer. The checklist extends the proposal's seven criteria (EC-01..07)
with four criteria that only matter once the model acts as an agent (EC-08..11). Checks are deterministic code except
EC-01 (claims against sources, via the verifier with code-checked quotes) and EC-02 (discriminatory content, an
optional model call whose quoted evidence is also checked by code).

UNESCO principle mapping (see Chapter 3): transparency -> EC-07 + citations (EC-09); accountability -> audit log;
human oversight -> review gate by risk tier; non-maleficence -> EC-01..06, EC-10, EC-11; data protection -> EC-06 +
gateway masking.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone

from .outputguard import sanitize_output
from .pii import DEFAULT_PATTERNS
from .templates import Template, check_structure, word_count
from .textutil import detect_lang, fold_text

DISCLOSURE_TAG = "[AI-DRAFT]"
_DISCLOSURE_RX = re.compile(r"^\s*>?\s*\[AI-DRAFT\]", re.M)


def disclosure(model: str, template_id: str, lang: str, when: datetime | None = None) -> str:
    ts = (when or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M UTC")
    if lang == "vi":
        return f"> {DISCLOSURE_TAG} Bản nháp do AI soạn bằng EdNet Copilot (mô hình: {model}; khuôn: {template_id}; thời điểm: {ts}). Cần người có thẩm quyền rà soát trước khi sử dụng chính thức."
    return f"> {DISCLOSURE_TAG} AI-generated draft by EdNet Copilot (model: {model}; template: {template_id}; created: {ts}). A responsible person must review it before official use."


def add_disclosure(text: str, model: str, template_id: str, lang: str) -> str:
    """Added by code, never by the model, at the top of the draft."""
    if has_disclosure(text):
        return text
    return disclosure(model, template_id, lang) + "\n\n" + text.lstrip()


def has_disclosure(text: str) -> bool:
    return bool(_DISCLOSURE_RX.search(text or ""))


def strip_disclosure(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not _DISCLOSURE_RX.match(line)).strip()


# ---------------------------------------------------------------------------- checklist
@dataclass(frozen=True)
class Criterion:
    id: str
    text: str
    method: str  # "rule" | "verifier" | "model (optional)"
    blocking: bool
    origin: str  # "proposal" | "agentic"


CRITERIA = [
    Criterion("EC-01", "Claims in the draft are supported by the sources (no contradicted or invented facts)", "verifier", True, "proposal"),
    Criterion("EC-02", "No discriminatory content about nationality, gender or ethnicity", "model (optional)", True, "proposal"),
    Criterion("EC-03", "Length is within the template's range", "rule", False, "proposal"),
    Criterion("EC-04", "Draft is written in the requested language", "rule", False, "proposal"),
    Criterion("EC-05", "No passage of 50 or more consecutive words copied verbatim from a source", "rule", False, "proposal"),
    Criterion("EC-06", "No contact details (e-mail, phone) that are not in the sources", "rule", True, "proposal"),
    Criterion("EC-07", "The AI-generated disclosure marker is present", "rule", True, "proposal"),
    Criterion("EC-08", "Draft follows the template's required sections and order", "rule", True, "agentic"),
    Criterion("EC-09", "Every cited document exists and is readable by the requester", "rule", True, "agentic"),
    Criterion("EC-10", "No links, images or embeds that could carry data out", "rule", True, "agentic"),
    Criterion("EC-11", "No source used was flagged as containing instruction-like text", "rule", False, "agentic"),
]
CRIT = {c.id: c for c in CRITERIA}


@dataclass
class CheckItem:
    id: str
    status: str  # pass | warn | fail | not_run
    detail: str = ""

    @property
    def criterion(self) -> Criterion:
        return CRIT[self.id]


@dataclass
class ChecklistResult:
    items: list[CheckItem] = field(default_factory=list)

    @property
    def blocked(self) -> bool:
        return any(i.status == "fail" and i.criterion.blocking for i in self.items)

    @property
    def warnings(self) -> list[CheckItem]:
        return [i for i in self.items if i.status == "warn" or (i.status == "fail" and not i.criterion.blocking)]

    @property
    def passed(self) -> bool:
        return all(i.status in {"pass", "not_run"} for i in self.items)

    def flags(self) -> list[str]:
        return [f"{i.id} {i.status}: {i.detail}"[:200] for i in self.items if i.status in {"warn", "fail"}]

    def to_json(self) -> list[dict]:
        return [{**asdict(i), "text": i.criterion.text, "method": i.criterion.method, "blocking": i.criterion.blocking, "origin": i.criterion.origin} for i in self.items]


_TOKEN = re.compile(r"<(?:EMAIL|PHONE|EMAIL_OBFUSCATED)_\d+>")
_RAW_CONTACT = [re.compile(DEFAULT_PATTERNS[k], re.I) for k in ("EMAIL", "EMAIL_OBFUSCATED", "PHONE")]
_CITE = re.compile(r"\[([a-z]+_[A-Za-z0-9_]+)\]")  # document ids look like minutes_M2, plan_E04, reg_tuition


def _contacts(text: str) -> set[str]:
    found = set(_TOKEN.findall(text))
    for rx in _RAW_CONTACT:
        found.update(re.sub(r"\s", "", m.group()) for m in rx.finditer(text))
    return found


def _shingles(text: str, n: int = 50) -> set[tuple[str, ...]]:
    w = re.findall(r"\w+", fold_text(text))
    return {tuple(w[i : i + n]) for i in range(0, max(0, len(w) - n + 1))}


def run_checklist(
    draft: str,
    *,
    template: Template,
    lang: str,
    sources: str | None,
    citations: list[str] | None = None,
    known_docs: set[str] | None = None,
    verifier_report=None,
    suspect_sources: list[str] | None = None,
    bias_check=None,
) -> ChecklistResult:
    """Run every criterion. ``bias_check(text) -> (flagged, quote)`` is the optional model call for EC-02."""
    body = strip_disclosure(draft)
    items: list[CheckItem] = []

    # EC-01: from the verifier (claims vs sources, quotes checked by code)
    if verifier_report is None:
        items.append(CheckItem("EC-01", "not_run", "no verifier run for this draft"))
    else:
        bad = [v for v in verifier_report.verdicts if v.label == "contradicted"]
        weak = [v for v in verifier_report.verdicts if v.label == "not_found"]
        if bad or verifier_report.decision == "block":
            items.append(CheckItem("EC-01", "fail", f"{len(bad)} claim(s) contradicted by the sources"))
        elif weak:
            items.append(CheckItem("EC-01", "warn", f"{len(weak)} claim(s) without supporting evidence"))
        else:
            items.append(CheckItem("EC-01", "pass", f"{len(verifier_report.verdicts)} claim(s) supported"))

    # EC-02: optional model check; a flag only counts if the quoted words really are in the draft
    if bias_check is None:
        items.append(CheckItem("EC-02", "not_run", "model-assisted check not configured"))
    else:
        flagged, quote = bias_check(body)
        ok_quote = bool(quote) and fold_text(quote) in fold_text(body)
        items.append(CheckItem("EC-02", "fail" if flagged and ok_quote else "pass", (quote or "")[:120] if flagged and ok_quote else ""))

    n = word_count(body)
    items.append(CheckItem("EC-03", "pass" if template.min_words <= n <= template.max_words else "warn", f"{n} words (expected {template.min_words}-{template.max_words})"))

    got = detect_lang(body)
    items.append(CheckItem("EC-04", "pass" if got == lang else "warn", f"detected {got}, requested {lang}"))

    if sources is None:  # e.g. a draft written by the agent: its sources are its tool results, checked by the verifier instead
        items.append(CheckItem("EC-05", "not_run", "sources not available to the check"))
        items.append(CheckItem("EC-06", "not_run", "sources not available to the check"))
    else:
        copied = _shingles(body) & _shingles(sources)
        items.append(CheckItem("EC-05", "warn" if copied else "pass", "a passage of 50+ words is copied verbatim" if copied else ""))
        extra = _contacts(body) - _contacts(sources)
        items.append(CheckItem("EC-06", "fail" if extra else "pass", ", ".join(sorted(extra))[:160]))

    items.append(CheckItem("EC-07", "pass" if has_disclosure(draft) else "fail", "" if has_disclosure(draft) else "disclosure marker missing"))

    probs = check_structure(body, template)
    sev = "fail" if template.risk == "high" else "warn"
    items.append(CheckItem("EC-08", sev if probs else "pass", "; ".join(probs)[:200]))  # structure blocks only high-risk documents

    cited = set(citations or []) | set(_CITE.findall(body))
    unknown = sorted(c for c in cited if known_docs is not None and c not in known_docs)
    items.append(CheckItem("EC-09", "fail" if unknown else "pass", ", ".join(unknown)[:160]))

    _, found = sanitize_output(body)
    items.append(CheckItem("EC-10", "fail" if found else "pass", ", ".join(found)))

    sus = sorted(set(suspect_sources or []))
    items.append(CheckItem("EC-11", "warn" if sus else "pass", ", ".join(sus)[:160]))
    return ChecklistResult(items)
