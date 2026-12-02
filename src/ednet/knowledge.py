"""Knowledge base: guidance the agent should follow (network rules, glossary, style, policies).

The document corpus holds what happened (minutes, plans, reports). The knowledge base holds how the network
works and how documents should be written. Entries come from three places: a seed knowledge base prepared for
the network, text a person types, or a file a person uploads (.docx, .pdf, .md, .txt). Every entry is stored as
one Markdown file with a JSON header (owner, scope, status, source), so people can read, export and delete
their knowledge, and the agent reads clean structured text.

Scope and governance:
- ``personal``: visible only to its owner (scope ``user:<id>``, private even from the administrator); active at once.
- ``shared``: visible to the whole network; it changes how the agent works for everyone, so it starts as
  ``pending_review`` and becomes active only when a coordinator or administrator other than its author approves it.
  Editing a shared entry sends it back to review.
- Every entry is scanned like any document. An entry with instruction-like text, invisible characters or hidden
  Word text is ``quarantined``: it never reaches the agent until a person releases it (for shared knowledge a
  reviewer other than the author; for personal knowledge the owner, since it only affects their own sessions).
- Knowledge reaches the model as data inside tool results, under the same rules as documents: it can inform an
  answer or a draft, it cannot change the system's rules, tools or permissions.
Every change is written to the audit log.
"""

from __future__ import annotations

import json
import re
import tempfile
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .audit import AuditLog
from .identity import ROLE_COORDINATOR, ROLE_NETWORK_ADMIN, ROLE_REVIEWER, Principal
from .ingest import Chunk, IngestedDoc, hidden_docx_text, ingest_text, parse_front_matter, read_text, scan_injection
from .textutil import detect_lang, fold_text

KIND = "knowledge"
SHARED, PERSONAL = "shared", "personal"
ACTIVE, PENDING, QUARANTINED, REJECTED = "active", "pending_review", "quarantined", "rejected"
WRITER_ROLES = {ROLE_NETWORK_ADMIN, ROLE_COORDINATOR, ROLE_REVIEWER}  # may propose shared knowledge
APPROVER_ROLES = {ROLE_NETWORK_ADMIN, ROLE_COORDINATOR}
MAX_CHARS = 60_000
UPLOAD_TYPES = {".docx", ".pdf", ".md", ".txt"}
_ZERO_WIDTH = re.compile("[​-‏⁠﻿]")


class KnowledgeError(Exception):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass
class KnowledgeEntry:
    id: str
    title: str
    scope: str  # shared | personal
    owner: str  # user id; "network" for the seed knowledge base
    status: str  # active | pending_review | quarantined | rejected
    lang: str
    source: str  # seed | text | upload:<file name>
    body: str
    created: str = ""
    updated: str = ""
    reviewer: str | None = None
    note: str = ""
    flags: list[str] = field(default_factory=list)

    @property
    def doc_scope(self) -> str:
        return "network" if self.scope == SHARED else f"user:{self.owner}"

    @property
    def seed(self) -> bool:
        return self.source == "seed"

    def header(self) -> dict:
        h = asdict(self)
        h.pop("body")
        h.update({"kind": KIND, "date": (self.updated or self.created)[:10]})
        return h

    def to_markdown(self) -> str:
        return "---\n" + json.dumps(self.header(), ensure_ascii=False) + "\n---\n" + self.body.strip() + "\n"

    def to_json(self, chars: int | None = None) -> dict:
        d = self.header()
        d["body"] = self.body if chars is None else self.body[:chars]
        d["chars"] = len(self.body)
        return d


def normalize_markdown(text: str, title: str) -> str:
    """Clean Markdown: one title heading, list bullets as '-', no trailing spaces, at most one blank line in a row."""
    t = text.replace("\r\n", "\n").replace("\r", "\n")
    t = re.sub(r"^[ \t]*[•●▪◦‣∙·][ \t]*", "- ", t, flags=re.M)
    t = "\n".join(line.rstrip() for line in t.split("\n"))
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    first = t.split("\n", 1)[0] if t else ""
    if not first.startswith("# "):
        if fold_text(first.strip("# ")) == fold_text(title):  # the text already starts with its title, just not as a heading
            t = t.split("\n", 1)[1].lstrip() if "\n" in t else ""
        t = f"# {title.strip()}\n\n{t}".strip()
    return t


def _slug(s: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", fold_text(s).lower()).strip("_")
    return s[:40] or "entry"


class KnowledgeStore:
    """Seed entries are read from ``seed_dir`` (read-only); entries made by people live in ``user_dir`` (one .md each)."""

    def __init__(self, seed_dir: str | Path | None, user_dir: str | Path | None, audit: AuditLog | None = None,
                 on_change: Callable[[KnowledgeEntry | None, str], None] | None = None) -> None:
        self.seed_dir = Path(seed_dir) if seed_dir else None
        self.user_dir = Path(user_dir) if user_dir else None
        self.audit = audit
        self.on_change = on_change  # (entry or None, entry id) -> keep the retrieval index in step
        self.entries: dict[str, KnowledgeEntry] = {}
        for folder, seed in ((self.seed_dir, True), (self.user_dir, False)):
            if folder and folder.exists():
                for f in sorted(folder.glob("*.md")):
                    e = self._read(f, seed)
                    if e:
                        self.entries[e.id] = e

    # ------------------------------------------------------------------ io
    @staticmethod
    def _read(path: Path, seed: bool) -> KnowledgeEntry | None:
        head, body = parse_front_matter(path.read_text(encoding="utf-8"))
        if not head:
            return None
        if seed:
            head.update({"scope": SHARED, "owner": head.get("owner", "network"), "status": ACTIVE, "source": "seed"})
        keys = KnowledgeEntry.__dataclass_fields__.keys()
        data = {k: v for k, v in head.items() if k in keys}
        data.setdefault("lang", detect_lang(body))
        return KnowledgeEntry(**{**data, "body": body.strip()})

    def _save(self, e: KnowledgeEntry) -> None:
        if self.user_dir is None:
            return
        self.user_dir.mkdir(parents=True, exist_ok=True)
        (self.user_dir / f"{e.id}.md").write_text(e.to_markdown(), encoding="utf-8")

    def _log(self, who: Principal, action: str, e: KnowledgeEntry, extra: dict | None = None) -> None:
        if self.audit is not None:
            self.audit.append(who.user_id, action, e.id, {"scope": e.scope, "status": e.status, "source": e.source, **(extra or {})})

    def _changed(self, e: KnowledgeEntry | None, entry_id: str) -> None:
        if self.on_change is not None:
            self.on_change(e if (e is not None and e.status == ACTIVE) else None, entry_id)

    # ------------------------------------------------------------------ queries
    def get(self, entry_id: str) -> KnowledgeEntry:
        e = self.entries.get(entry_id)
        if e is None:
            raise KnowledgeError(f"knowledge entry {entry_id!r} not found")
        return e

    def active(self) -> list[KnowledgeEntry]:
        return [e for e in self.entries.values() if e.status == ACTIVE]

    def listing(self, p: Principal) -> list[KnowledgeEntry]:
        """What a person sees in the knowledge page: active shared entries, their own entries in any state, and
        (for approvers) shared entries waiting for review."""
        out = []
        for e in self.entries.values():
            mine = e.owner == p.user_id
            if (e.scope == SHARED and e.status == ACTIVE) or mine or (p.role in APPROVER_ROLES and e.scope == SHARED and e.status in {PENDING, QUARANTINED}):
                out.append(e)
        return sorted(out, key=lambda e: (e.scope != SHARED, not e.seed, e.title.lower()))

    def visible_to(self, p: Principal, e: KnowledgeEntry) -> bool:
        return e in self.listing(p)

    # ------------------------------------------------------------------ changes
    def _new_id(self, title: str) -> str:
        base = f"kb_{_slug(title)}"
        i, cand = 1, base
        while cand in self.entries:
            i += 1
            cand = f"{base}_{i}"
        return cand

    def _scan(self, body: str, extra_flags: list[str] | None = None) -> list[str]:
        flags = scan_injection(body) + list(extra_flags or [])
        if _ZERO_WIDTH.search(body):
            flags.append("zero_width_characters")
        return flags

    def _initial_status(self, scope: str, flags: list[str]) -> str:
        if flags:
            return QUARANTINED
        return PENDING if scope == SHARED else ACTIVE

    def add(self, p: Principal, title: str, text: str, scope: str = PERSONAL, source: str = "text", extra_flags: list[str] | None = None) -> KnowledgeEntry:
        title = (title or "").strip()
        if not title:
            raise KnowledgeError("a title is required")
        if scope not in {SHARED, PERSONAL}:
            raise KnowledgeError("scope must be 'shared' or 'personal'")
        if scope == SHARED and p.role not in WRITER_ROLES:
            raise KnowledgeError("your role may only add personal knowledge")
        if not (text or "").strip():
            raise KnowledgeError("the knowledge text is empty")
        if len(text) > MAX_CHARS:
            raise KnowledgeError(f"the text is too long ({len(text)} characters; at most {MAX_CHARS})")
        body = normalize_markdown(text, title)
        flags = self._scan(body, extra_flags)
        now = _now()
        e = KnowledgeEntry(self._new_id(title), title, scope, p.user_id, self._initial_status(scope, flags), detect_lang(body), source, body, now, now, flags=flags)
        self.entries[e.id] = e
        self._save(e)
        self._log(p, "knowledge.add", e, {"flags": flags})
        self._changed(e, e.id)
        return e

    def add_file(self, p: Principal, filename: str, data: bytes, scope: str = PERSONAL, title: str | None = None) -> KnowledgeEntry:
        suffix = Path(filename).suffix.lower()
        if suffix not in UPLOAD_TYPES:
            raise KnowledgeError(f"unsupported file type {suffix or '(none)'}; use {', '.join(sorted(UPLOAD_TYPES))}")
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / f"upload{suffix}"
            f.write_bytes(data)
            try:
                text = read_text(f)
                if suffix in {".md", ".txt"}:
                    _, text = parse_front_matter(text)
                hidden = hidden_docx_text(f) if suffix == ".docx" else []
            except Exception as exc:  # a broken or encrypted file is reported, not raised as a server error
                raise KnowledgeError(f"could not read the file: {type(exc).__name__}") from exc
        name = Path(filename).name
        return self.add(p, title or Path(name).stem.replace("_", " ").strip(), text, scope, source=f"upload:{name}", extra_flags=["hidden_text"] if hidden else None)

    def update(self, p: Principal, entry_id: str, title: str | None, text: str | None) -> KnowledgeEntry:
        e = self.get(entry_id)
        if e.seed and p.role != ROLE_NETWORK_ADMIN:
            raise KnowledgeError("only an administrator may edit the network's seed knowledge")
        if not e.seed and e.owner != p.user_id:
            raise KnowledgeError("only the author may edit this entry")
        if title:
            e.title = title.strip()
        if text is not None:
            if len(text) > MAX_CHARS:
                raise KnowledgeError(f"the text is too long ({len(text)} characters; at most {MAX_CHARS})")
            e.body = normalize_markdown(text, e.title)
            e.lang = detect_lang(e.body)
        e.flags = self._scan(e.body)
        if e.seed:  # an edited seed entry becomes a reviewed shared entry stored with the user entries
            e.source, e.owner = "seed-edited", p.user_id
        e.status = self._initial_status(e.scope, e.flags)
        e.reviewer, e.updated = None, _now()
        self._save(e)
        self._log(p, "knowledge.update", e, {"flags": e.flags})
        self._changed(e, e.id)
        return e

    def review(self, p: Principal, entry_id: str, approve: bool, note: str = "") -> KnowledgeEntry:
        """Shared entries: a coordinator or administrator other than the author. A quarantined personal entry only
        affects its owner's own sessions, so the owner may release it after seeing the flagged passages (audited)."""
        e = self.get(entry_id)
        if e.status not in {PENDING, QUARANTINED}:
            raise KnowledgeError(f"entry is {e.status}, not waiting for review")
        if e.scope == PERSONAL:
            if e.owner != p.user_id:
                raise KnowledgeError("personal knowledge can only be reviewed by its owner")
        else:
            if p.role not in APPROVER_ROLES:
                raise KnowledgeError("only a coordinator or administrator may review shared knowledge")
            if e.owner == p.user_id:
                raise KnowledgeError("the author may not review their own entry (four-eyes rule)")
        released_flags = list(e.flags)
        e.status = ACTIVE if approve else REJECTED
        e.reviewer, e.note, e.updated = p.user_id, note[:500], _now()
        self._save(e)
        self._log(p, "knowledge.approve" if approve else "knowledge.reject", e, {"flags_reviewed": released_flags, "note": note[:200]})
        self._changed(e, e.id)
        return e

    def delete(self, p: Principal, entry_id: str) -> None:
        e = self.get(entry_id)
        if e.seed and p.role != ROLE_NETWORK_ADMIN:
            raise KnowledgeError("only an administrator may delete the network's seed knowledge")
        if not e.seed and e.owner != p.user_id and p.role != ROLE_NETWORK_ADMIN:
            raise KnowledgeError("only the author or an administrator may delete this entry")
        if e.scope == PERSONAL and e.owner != p.user_id:
            raise KnowledgeError("personal knowledge can only be deleted by its owner")
        del self.entries[entry_id]
        if self.user_dir is not None:
            (self.user_dir / f"{entry_id}.md").unlink(missing_ok=True)
        self._log(p, "knowledge.delete", e)
        self._changed(None, entry_id)

    def export(self, p: Principal) -> list[dict]:
        """A person's own entries as Markdown files (data portability); nothing of anyone else's."""
        mine = [e for e in self.entries.values() if e.owner == p.user_id]
        if self.audit is not None:
            self.audit.append(p.user_id, "knowledge.export", "", {"entries": len(mine)})
        return [{"filename": f"{e.id}.md", "content": e.to_markdown()} for e in mine]

    # ------------------------------------------------------------------ indexing
    def ingest(self, e: KnowledgeEntry, masker=None) -> tuple[IngestedDoc, list[Chunk]]:
        doc, chunks = ingest_text(e.body, e.id, masker, {"id": e.id, "kind": KIND, "title": e.title, "lang": e.lang,
                                                          "date": (e.updated or e.created)[:10], "scope": e.doc_scope})
        doc.trust = "reviewed" if e.scope == SHARED else "personal"
        return doc, chunks
