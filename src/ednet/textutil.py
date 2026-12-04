"""Small text utilities shared by ingest, retrieval, verification and scoring.

Everything here is deterministic and dependency-free so the offline tests and the
deterministic verifier tier never need a model.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
_MONTH_NUM = {m.lower(): i + 1 for i, m in enumerate(MONTHS_EN)}
_MONTH_NUM.update({m[:3].lower(): i + 1 for i, m in enumerate(MONTHS_EN)})

_VI_MARKS = set("ăâđêôơưĂÂĐÊÔƠƯ")
_VI_TONED = set("áàảãạắằẳẵặấầẩẫậéèẻẽẹếềểễệíìỉĩịóòỏõọốồổỗộớờởỡợúùủũụứừửữựýỳỷỹỵ")


def fold_text(text: str) -> str:
    """Lowercase and strip diacritics (đ -> d). Used for diacritic-insensitive matching."""
    out = []
    for ch in text:
        if ch in "đĐ":
            out.append("d")
        else:
            out.append("".join(c for c in unicodedata.normalize("NFD", ch) if unicodedata.category(c) != "Mn"))
    return "".join(out).lower()


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


_EN_STOP = frozenset("the and of to in is for with on was by be will are that this from at as has have were it".split())
_VI_STOP = frozenset("của và các được cho là trong không với này những một có đã sẽ về theo tại người ngày cần đến từ".split())
_WORD = re.compile(r"[^\W\d_]+")


_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")


def detect_lang(text: str) -> str:
    """'vi', 'en' or 'other'. Votes on common function words first; Vietnamese personal names in an English text carry
    many diacritics, so a letter-based ratio alone misjudges short texts. Falls back to the share of Vietnamese letters,
    ignoring capitalised words (names). A text written mostly in CJK script is 'other' (seen once on the test set: an
    answer in Chinese to an English question). Heuristic, fast, no model."""
    letters_all = [c for c in text if c.isalpha()]
    if letters_all and sum(1 for c in letters_all if _CJK.match(c)) / len(letters_all) > 0.3:
        return "other"
    words = _WORD.findall(text)
    low = [w.lower() for w in words]
    en, vi = sum(w in _EN_STOP for w in low), sum(w in _VI_STOP for w in low)
    if en + vi >= 3 and en != vi:
        return "vi" if vi > en else "en"
    letters = [c for w in words if not w[:1].isupper() for c in w] or [c for c in text if c.isalpha()]
    if not letters:
        return "en"
    share = sum(1 for c in letters if c in _VI_MARKS or c.lower() in _VI_TONED) / len(letters)
    return "vi" if share > 0.04 else "en"


_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Diacritic-insensitive syllable tokens plus adjacent bigrams (approximates Vietnamese words).

    Dates in any supported format also yield one language-independent token (``dt20260225``), so an English
    query and a Vietnamese document that mention the same day match lexically."""
    toks = _TOKEN_RE.findall(fold_text(text))
    dates = [f"dt{d.replace('-', '')}" for d in sorted(parse_dates(text))]
    return toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])] + dates


# ---------------------------------------------------------------- dates
def fmt_date(iso: str, lang: str) -> str:
    d = date.fromisoformat(iso)
    if lang == "vi":
        return f"ngày {d.day} tháng {d.month} năm {d.year}"
    return f"{d.day} {MONTHS_EN[d.month - 1]} {d.year}"


_DATE_PATTERNS = [
    # 2026-10-15
    (re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)"), lambda m: (int(m[1]), int(m[2]), int(m[3]))),
    # 15 January 2026 / 15 Jan 2026
    (re.compile(r"(?<!\d)(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9})\.?,?\s+(\d{4})"), lambda m: (int(m[3]), _MONTH_NUM.get(m[2].lower()), int(m[1]))),
    # January 15, 2026
    (re.compile(r"([A-Za-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,\s+(\d{4})"), lambda m: (int(m[3]), _MONTH_NUM.get(m[1].lower()), int(m[2]))),
    # ngày 15 tháng 1 năm 2026 / 15 tháng 1 năm 2026
    (re.compile(r"(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+(\d{4})", re.I), lambda m: (int(m[3]), int(m[2]), int(m[1]))),
    # 15/01/2026 or 15/1/2026 (day first, Vietnamese convention)
    (re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})/(\d{4})(?!\d)"), lambda m: (int(m[3]), int(m[2]), int(m[1]))),
]


def parse_dates(text: str) -> set[str]:
    """All dates in the text, normalised to ISO. Unparseable matches are skipped, never guessed."""
    found: set[str] = set()
    for rx, conv in _DATE_PATTERNS:
        for m in rx.finditer(text):
            y, mo, d = conv(m)
            if mo is None:
                continue
            try:
                found.add(date(y, mo, d).isoformat())
            except ValueError:
                continue
    return found


# ---------------------------------------------------------------- numbers and names
_NUM_RE = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)?%?")


def numbers_in(text: str) -> set[str]:
    """Numbers as canonical strings, excluding digits that belong to dates and PII tokens."""
    cleaned = re.sub(r"<[A-Z_]+_\d+>", " ", text)
    for rx, _ in _DATE_PATTERNS:
        cleaned = rx.sub(" ", cleaned)
    out = set()
    for m in _NUM_RE.findall(cleaned):
        out.add(m.replace(",", ".").rstrip("%") if not m.endswith("%") else m.replace(",", ".").rstrip("%") + "%")
    return out


_NAME_RE = re.compile(r"(?:[A-ZÀ-Ỹ][a-zà-ỹ]+)(?:\s+[A-ZÀ-Ỹ][a-zà-ỹ]+){1,3}")


def proper_names_in(text: str) -> set[str]:
    """Capitalised multi-word spans (people and organisations), folded for comparison."""
    return {fold_text(normalize_ws(m)) for m in _NAME_RE.findall(text)}


def contains_fold(haystack: str, needle: str) -> bool:
    return normalize_ws(fold_text(needle)) in normalize_ws(fold_text(haystack))
