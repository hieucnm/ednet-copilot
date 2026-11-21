"""Domain packs: everything that is about one domain and not about governance.

A pack is a directory of data plus an optional ``pack.json`` with a short domain addendum that is appended to the
generic prompts (terminology, how to cite, what counts as the current rule). The core (gateway, PII, tools, verifier,
approval, audit, agent loop) never changes between packs; E4 measures that by counting the core files touched when a
second pack was added. Pack 1 (the education network) needs no addendum.

Contract a pack must satisfy: ``facts.json`` (``people`` for the PII directory, ``institutions`` for scoring),
``corpus/*.md`` with a JSON front matter (id, kind, title, lang, date, scope), ``tasks.json`` with gold answers,
and a ``kpi.csv`` in the shared six-column schema (it may be a header only).
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Pack:
    name: str = "default"
    title: str = ""
    addendum: str = ""
    glossary: dict[str, str] = field(default_factory=dict)

    def prompt(self, base: str, template: bool = False) -> str:
        """``template=True`` when ``base`` is later passed through ``str.format``: braces in the added text are escaped."""
        if not self.addendum and not self.glossary:
            return base
        gloss = "\n".join(f"- {en} = {vi}" for en, vi in self.glossary.items())
        extra = "\n\nDOMAIN NOTES (" + (self.title or self.name) + "):\n" + self.addendum.strip() + (("\nGlossary:\n" + gloss) if gloss else "")
        return base + (extra.replace("{", "{{").replace("}", "}}") if template else extra)


def load_pack(data_dir: str | Path) -> Pack:
    p = Path(data_dir) / "pack.json"
    if not p.exists():
        return Pack()
    d = json.loads(p.read_text(encoding="utf-8"))
    return Pack(d.get("name", "pack"), d.get("title", ""), d.get("addendum", ""), d.get("glossary", {}))
