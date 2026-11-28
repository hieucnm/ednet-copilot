"""Document templates: the communication toolkit of the thesis (objective MT2).

A template fixes what a document must look like (required sections in order, length range, risk tier), so drafts
have a predictable structure that code can check. Built-in templates cover the proposal's five document types plus
a reminder letter. Users can create their own templates from the UI; those are stored as JSON and pass the same
validation. A template never contains governance rules (disclosure, review): those are added by the system.

Section headings are matched by any of their aliases (English or Vietnamese), diacritic- and case-insensitive, so
one template serves both languages.
"""

from __future__ import annotations

import json
import re
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .textutil import fold_text

RISKS = ("high", "medium", "low")
LANGS = ("en", "vi")


@dataclass(frozen=True)
class Section:
    key: str
    en: str
    vi: str

    def aliases(self) -> list[str]:
        return [self.en, self.vi]


@dataclass
class Template:
    id: str
    title: str
    purpose: str
    risk: str  # high: a person must review before release; medium/low: verification only
    sections: list[Section]
    min_words: int = 60
    max_words: int = 1500
    guidance: str = ""  # extra writing instructions for the model
    builtin: bool = True
    author: str = "system"

    def to_json(self) -> dict:
        d = asdict(self)
        d["sections"] = [asdict(s) for s in self.sections]
        return d

    @staticmethod
    def from_json(d: dict) -> "Template":
        secs = [Section(**s) for s in d.get("sections", [])]
        return Template(d["id"], d["title"], d.get("purpose", ""), d.get("risk", "medium"), secs, int(d.get("min_words", 60)), int(d.get("max_words", 1500)),
                        d.get("guidance", ""), bool(d.get("builtin", False)), d.get("author", "user"))

    def instructions(self, lang: str) -> str:
        """The part of a prompt that tells the model the output contract of this template."""
        heads = "\n".join(f"## {s.en if lang == 'en' else s.vi}" for s in self.sections)
        lang_name = "English" if lang == "en" else "Vietnamese"
        return (f"Write a {self.title} in {lang_name}. Use exactly these Markdown section headings, in this order:\n{heads}\n"
                f"Length: {self.min_words}-{self.max_words} words. Use only facts from the sources; if a field is unknown write \"not stated\" "
                f"(Vietnamese: \"không nêu\"). Do not add any disclosure line: the system adds it.\n" + (f"Guidance: {self.guidance}\n" if self.guidance else ""))


def _s(key: str, en: str, vi: str) -> Section:
    return Section(key, en, vi)


BUILTIN: list[Template] = [
    Template("meeting_minutes", "Meeting minutes", "Official record of a network meeting: decisions and commitments with owner and deadline.", "high",
             [_s("info", "Meeting information", "Thông tin cuộc họp"), _s("agenda", "Agenda items discussed", "Nội dung thảo luận"),
              _s("decisions", "Decisions", "Quyết định"), _s("actions", "Action items", "Việc cần làm"), _s("next", "Next meeting", "Cuộc họp tiếp theo")],
             80, 1200, "List each action item as: owner, action, deadline (YYYY-MM-DD or not stated)."),
    Template("document_summary", "Document summary", "Short summary of one or more documents for partner institutions.", "medium",
             [_s("summary", "Summary", "Tóm tắt"), _s("key_points", "Key points", "Các ý chính"), _s("sources", "Sources", "Nguồn")], 60, 500),
    Template("curriculum_framework", "Joint curriculum framework", "Outline of a joint programme or course shared by member institutions.", "high",
             [_s("overview", "Programme overview", "Tổng quan chương trình"), _s("outcomes", "Learning outcomes", "Chuẩn đầu ra"),
              _s("structure", "Course structure", "Cấu trúc học phần"), _s("roles", "Institution roles", "Vai trò các đơn vị"), _s("assessment", "Assessment", "Đánh giá")],
             200, 1500),
    Template("lecture_content", "Lecture content", "Teaching material for one session of a shared course.", "medium",
             [_s("objectives", "Learning objectives", "Mục tiêu bài học"), _s("content", "Content", "Nội dung"), _s("activities", "Activities", "Hoạt động"),
              _s("reading", "Further reading", "Tài liệu đọc thêm")], 200, 1500),
    Template("collaboration_framework", "Collaboration framework", "Draft agreement on what each partner contributes.", "high",
             [_s("parties", "Parties", "Các bên"), _s("scope", "Scope of collaboration", "Phạm vi hợp tác"), _s("contributions", "Contributions", "Đóng góp của các bên"),
              _s("governance", "Governance and review", "Quản lý và rà soát"), _s("duration", "Duration", "Thời hạn")], 150, 1500),
    Template("reminder_letter", "Reminder letter", "Short reminder about overdue or upcoming commitments.", "medium",
             [_s("greeting", "Greeting", "Lời chào"), _s("items", "Items", "Nội dung nhắc"), _s("closing", "Closing", "Lời kết")], 40, 400),
]

_ID_RX = re.compile(r"^[a-z][a-z0-9_]{2,40}$")


class TemplateError(ValueError):
    pass


def validate(t: Template) -> None:
    if not _ID_RX.match(t.id):
        raise TemplateError("id must be 3-41 characters: lowercase letters, digits, underscore, starting with a letter")
    if t.risk not in RISKS:
        raise TemplateError(f"risk must be one of {RISKS}")
    if not t.title.strip():
        raise TemplateError("title is required")
    if not (1 <= len(t.sections) <= 12):
        raise TemplateError("a template needs 1 to 12 sections")
    keys = [s.key for s in t.sections]
    if len(set(keys)) != len(keys) or not all(_ID_RX.match(k) or re.match(r"^[a-z][a-z0-9_]{1,40}$", k) for k in keys):
        raise TemplateError("section keys must be unique lowercase identifiers")
    if not all(s.en.strip() and s.vi.strip() for s in t.sections):
        raise TemplateError("every section needs an English and a Vietnamese heading")
    if not (10 <= t.min_words < t.max_words <= 5000):
        raise TemplateError("word range must satisfy 10 <= min < max <= 5000")
    if len(t.guidance) > 2000:
        raise TemplateError("guidance is limited to 2000 characters")


class TemplateStore:
    """Built-in templates plus user templates persisted to one JSON file. User templates cannot replace built-in ones."""

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path) if path else None
        self._lock = threading.Lock()
        self._user: dict[str, Template] = {}
        if self._path and self._path.exists():
            for d in json.loads(self._path.read_text(encoding="utf-8")):
                t = Template.from_json(d)
                t.builtin = False
                self._user[t.id] = t

    def all(self) -> list[Template]:
        return list(BUILTIN) + sorted(self._user.values(), key=lambda t: t.id)

    def get(self, template_id: str) -> Template:
        for t in self.all():
            if t.id == template_id:
                return t
        raise TemplateError(f"unknown template {template_id!r}; available: {', '.join(t.id for t in self.all())}")

    def create(self, t: Template, author: str) -> Template:
        t.builtin, t.author = False, author
        validate(t)
        with self._lock:
            if any(b.id == t.id for b in BUILTIN) or t.id in self._user:
                raise TemplateError(f"template id {t.id!r} already exists")
            self._user[t.id] = t
            self._save()
        return t

    def delete(self, template_id: str) -> None:
        with self._lock:
            if template_id not in self._user:
                raise TemplateError("only user-created templates can be deleted")
            del self._user[template_id]
            self._save()

    def _save(self) -> None:
        if self._path:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps([t.to_json() for t in self._user.values()], ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------------------- structure check
_HEAD = re.compile(r"^\s{0,3}#{1,6}\s+(.+?)\s*#*\s*$", re.M)


def headings(text: str) -> list[str]:
    return [fold_text(h).strip(" :") for h in _HEAD.findall(text)]


def word_count(text: str) -> int:
    return len(re.findall(r"\w+", text))


def check_structure(text: str, t: Template) -> list[str]:
    """Problems with a draft against its template: missing or out-of-order sections. Empty list = conforms."""
    hs = headings(text)
    pos: list[int] = []
    problems: list[str] = []
    for s in t.sections:
        idx = next((i for i, h in enumerate(hs) if any(fold_text(a) == h or fold_text(a) in h for a in s.aliases())), None)
        if idx is None:
            problems.append(f"missing section: {s.en} / {s.vi}")
        else:
            pos.append(idx)
    if pos != sorted(pos):
        problems.append("sections are not in the template order")
    return problems


def skeleton(t: Template, lang: str, fill: dict[str, str] | None = None) -> str:
    """A conforming Markdown body for ``t``; ``fill`` maps section key -> text. Used by offline fakes and tests."""
    fill = fill or {}
    none = "not stated" if lang == "en" else "không nêu"
    return "\n\n".join(f"## {s.en if lang == 'en' else s.vi}\n{fill.get(s.key) or none}" for s in t.sections)
