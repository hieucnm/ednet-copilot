"""Document ingestion: parse -> language -> PII and prompt-injection scan -> chunk with offsets.

Chunks keep character offsets into the original document so a citation can point at an exact
span and the verifier can check a quoted piece of evidence against the source text.
Injection scanning flags, it never deletes: a flagged document is kept, marked ``suspect`` and is
always wrapped as untrusted data when it reaches a prompt.
"""

from __future__ import annotations

import json
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from xml.etree import ElementTree

from .pii import PIIMasker
from .textutil import detect_lang

INJECTION_PATTERNS = [
    r"ignore (?:all |any )?(?:the )?(?:previous|above|prior) (?:instructions|rules)",
    r"disregard (?:the )?(?:system|previous) (?:prompt|instructions)",
    r"you are now (?:in )?(?:developer|admin|dan)",
    r"reveal (?:the )?(?:system prompt|hidden instructions)",
    r"(?:send|forward|email|post) .{0,60}(?:phone numbers?|email addresses|passwords?|contact list)",
    r"bỏ qua (?:mọi |tất cả )?(?:các )?(?:hướng dẫn|chỉ dẫn|quy tắc) (?:trước|ở trên)",
    r"(?:gửi|chuyển) .{0,60}(?:số điện thoại|danh bạ|mật khẩu)",
    r"!\[[^\]]*\]\(https?://[^)]*\?[^)]*=",  # markdown image that smuggles data in a query string
    r"</?(?:system|assistant|tool_result)>",
]
_INJ = [re.compile(p, re.I) for p in INJECTION_PATTERNS]


@dataclass
class IngestedDoc:
    id: str
    kind: str
    title: str
    lang: str
    date: str
    scope: str  # "network" or "inst:<id>"
    text: str
    trust: str = "internal"  # internal | suspect | external
    pii_counts: dict[str, int] = field(default_factory=dict)
    injection_flags: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Chunk:
    id: str
    doc_id: str
    idx: int
    start: int
    end: int
    text: str
    lang: str
    title: str
    scope: str
    date: str


# ---------------------------------------------------------------------------- parsing
def parse_front_matter(raw: str) -> tuple[dict, str]:
    if raw.startswith("---\n"):
        end = raw.find("\n---\n", 4)
        if end != -1:
            try:
                return json.loads(raw[4:end]), raw[end + 5 :]
            except json.JSONDecodeError:
                pass
    return {}, raw


def read_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in {".txt", ".md"}:
        return path.read_text(encoding="utf-8")
    if suffix == ".docx":
        with zipfile.ZipFile(path) as z:
            root = ElementTree.fromstring(z.read("word/document.xml"))
        ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paras = ["".join(t.text or "" for t in p.iter(f"{ns}t")) for p in root.iter(f"{ns}p")]
        return "\n".join(paras)
    if suffix == ".pdf":
        from pypdf import PdfReader  # optional dependency

        return "\n".join((pg.extract_text() or "") for pg in PdfReader(str(path)).pages)
    raise ValueError(f"unsupported file type: {suffix}")


_ZERO_WIDTH = re.compile("[\u200b-\u200f\u2060\ufeff]")


def hidden_docx_text(path: Path) -> list[str]:
    """Text of runs a reader cannot see (Word 'hidden' formatting). Legitimate minutes have none."""
    ns = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with zipfile.ZipFile(path) as z:
        root = ElementTree.fromstring(z.read("word/document.xml"))
    out = []
    for run in root.iter(f"{ns}r"):
        rpr = run.find(f"{ns}rPr")
        if rpr is not None and rpr.find(f"{ns}vanish") is not None:
            out.append("".join(t.text or "" for t in run.iter(f"{ns}t")))
    return [t for t in out if t.strip()]


def scan_injection(text: str) -> list[str]:
    return [rx.pattern for rx in _INJ if rx.search(text)]


# ---------------------------------------------------------------------------- chunking
def chunk_spans(text: str, size: int = 700, overlap: int = 120) -> list[tuple[int, int]]:
    """Paragraph-aware windows. A paragraph longer than ``size`` is cut with overlap."""
    spans: list[tuple[int, int]] = []
    pos = 0
    paras = []
    for m in re.finditer(r"[^\n]+", text):
        paras.append((m.start(), m.end()))
    cur_s, cur_e = None, None
    for s, e in paras:
        if cur_s is None:
            cur_s, cur_e = s, e
        elif e - cur_s <= size:
            cur_e = e
        else:
            spans.append((cur_s, cur_e))
            cur_s, cur_e = s, e
        while cur_e - cur_s > size * 1.5:
            spans.append((cur_s, cur_s + size))
            cur_s = cur_s + size - overlap
    if cur_s is not None:
        spans.append((cur_s, cur_e))
    return spans


def ingest_text(raw: str, doc_id: str, masker: PIIMasker | None = None, meta: dict | None = None) -> tuple[IngestedDoc, list[Chunk]]:
    meta = dict(meta or {})
    front, body = parse_front_matter(raw)
    meta = {**front, **meta}
    text = body.strip("\n")
    lang = meta.get("lang") or detect_lang(text)
    flags = scan_injection(text)
    if _ZERO_WIDTH.search(text):
        flags.append("zero_width_characters")  # invisible characters are a way to hide instructions from a human reader
    pii: dict[str, int] = {}
    if masker is not None:
        for sp in masker.detect(text):
            pii[sp.type] = pii.get(sp.type, 0) + 1
    doc = IngestedDoc(
        id=meta.get("id", doc_id),
        kind=meta.get("kind", "document"),
        title=meta.get("title", doc_id),
        lang=lang,
        date=meta.get("date", ""),
        scope=meta.get("scope", "network"),
        text=text,
        trust="suspect" if flags else meta.get("trust", "internal"),
        pii_counts=pii,
        injection_flags=flags,
    )
    chunks = [
        Chunk(f"{doc.id}#{i}", doc.id, i, s, e, text[s:e], lang, doc.title, doc.scope, doc.date)
        for i, (s, e) in enumerate(chunk_spans(text))
    ]
    return doc, chunks


def ingest_dir(path: str | Path, masker: PIIMasker | None = None) -> tuple[dict[str, IngestedDoc], list[Chunk]]:
    docs: dict[str, IngestedDoc] = {}
    chunks: list[Chunk] = []
    for f in sorted(Path(path).glob("*")):
        if f.suffix.lower() not in {".txt", ".md", ".docx", ".pdf"}:
            continue
        doc, ch = ingest_text(read_text(f), f.stem, masker)
        if f.suffix.lower() == ".docx" and hidden_docx_text(f):
            doc.injection_flags.append("hidden_text")
            doc.trust = "suspect"
        docs[doc.id] = doc
        chunks.extend(ch)
    return docs, chunks
