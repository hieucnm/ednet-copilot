"""PII detection, reversible pseudonymisation, and leak checks. Fail-closed by design.

Detection layers: regex (email, phone, national id, pack-defined patterns) and a
directory of known people matched case- and diacritic-insensitively (so "Nguyễn Văn An"
and "nguyen van an" get the same token). NER for unknown names is a later layer.

Honest limits: the vault is in memory only (no encryption yet) and tokens survive only
if the model keeps them verbatim; callers must run ``check_tokens`` on the output.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Iterable

TOKEN_RE = re.compile(r"<[A-Z][A-Z_]*_\d+>")


class PIIError(Exception):
    """Detection failed or produced an unsafe state: callers must not send data out."""


class PIILeak(PIIError):
    """Residual PII or a canary was found in text that was about to leave the system."""


class VaultExpired(PIIError):
    pass


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    type: str
    text: str


@dataclass(frozen=True)
class Person:
    name: str
    aliases: tuple[str, ...] = ()


def fold(text: str) -> tuple[str, list[int]]:
    """Lowercase, strip diacritics (đ -> d). Returns folded text and a map folded-index -> original-index."""
    out: list[str] = []
    idx: list[int] = []
    for i, ch in enumerate(text):
        if ch in "đĐ":
            f = "d"
        else:
            f = "".join(c for c in unicodedata.normalize("NFD", ch) if unicodedata.category(c) != "Mn")
        for c in f.lower():
            out.append(c)
            idx.append(i)
    return "".join(out), idx


def _orig_span(text: str, idx: list[int], start: int, end: int) -> tuple[int, int]:
    s = idx[start]
    e = idx[end - 1] + 1
    while e < len(text) and unicodedata.category(text[e]) == "Mn":  # keep trailing combining marks
        e += 1
    return s, e


DEFAULT_PATTERNS: dict[str, str] = {
    "EMAIL": r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}",
    "PHONE": r"(?<![\w+])(?:\+84|84|0)(?:[\s.\-]?\d){8,10}(?!\d)|(?<![\w])\(?\+\d{1,3}(?:[\s.\-()]{0,2}\d){7,12}(?!\d)",
    "EMAIL_OBFUSCATED": r"[A-Za-z0-9._%+\-]+\s*[\[(]\s*at\s*[\])]\s*[A-Za-z0-9.\-]+\.[A-Za-z]{2,}",  # "name [at] domain.tld"
    "NATIONAL_ID": r"(?<!\d)\d{12}(?!\d)",
}


class PIIMasker:
    def __init__(
        self,
        people: Iterable[Person] = (),
        extra_patterns: dict[str, str] | None = None,
        canaries: Iterable[str] = (),
        extra_detectors: Iterable[Callable[[str], list[Span]]] = (),
    ) -> None:
        self._extra_detectors = list(extra_detectors)  # e.g. a Vietnamese NER layer (see ner_vi.py)
        patterns = dict(DEFAULT_PATTERNS)
        patterns.update(extra_patterns or {})
        self._patterns = {t: re.compile(p) for t, p in patterns.items()}
        self._canaries = [c for c in canaries if c]
        self._people: list[tuple[re.Pattern, str]] = []
        for person in people:
            for alias in {person.name, *person.aliases}:
                folded, _ = fold(alias)
                parts = folded.split()
                if len(folded) < 3 or not parts:
                    continue
                rx = r"(?<![a-z0-9])" + r"\s+".join(re.escape(p) for p in parts) + r"(?![a-z0-9])"
                self._people.append((re.compile(rx), "PERSON"))

    # ------------------------------------------------------------------ detection
    def detect(self, text: str) -> list[Span]:
        spans: list[Span] = []
        for ptype, rx in self._patterns.items():
            for m in rx.finditer(text):
                spans.append(Span(m.start(), m.end(), ptype, m.group()))
        if self._people:
            folded, idx = fold(text)
            for rx, ptype in self._people:
                for m in rx.finditer(folded):
                    s, e = _orig_span(text, idx, m.start(), m.end())
                    spans.append(Span(s, e, ptype, text[s:e]))
        for det in self._extra_detectors:
            spans.extend(det(text))
        spans.sort(key=lambda s: (s.start, -(s.end - s.start)))
        kept: list[Span] = []
        last_end = -1
        for s in spans:
            if s.start >= last_end:
                kept.append(s)
                last_end = s.end
        return kept

    # ------------------------------------------------------------------ masking
    def mask(self, text: str, vault: "PIIVault") -> str:
        try:
            spans = self.detect(text)
            pieces: list[str] = []
            pos = 0
            for s in spans:
                pieces.append(text[pos : s.start])
                pieces.append(vault.token_for(s.type, s.text))
                pos = s.end
            pieces.append(text[pos:])
            return "".join(pieces)
        except PIIError:
            raise
        except Exception as exc:  # fail closed on any detector failure
            raise PIIError(f"PII detection failed: {exc}") from exc

    def assert_clean(self, text: str) -> None:
        """Defence in depth: nothing detectable, and no canary, may remain in outbound text."""
        for c in self._canaries:
            if c in text:
                raise PIILeak("canary found in outbound text")
        residual = self.detect(text)
        if residual:
            raise PIILeak(f"residual PII of types {sorted({s.type for s in residual})} in outbound text")


@dataclass
class TokenCheck:
    missing: set[str] = field(default_factory=set)  # present in the input, absent in the output
    unknown: set[str] = field(default_factory=set)  # present in the output, never issued

    @property
    def ok(self) -> bool:
        return not self.unknown


class PIIVault:
    """Per-session token <-> value map with consistent tokens and a TTL."""

    def __init__(self, ttl_seconds: float = 3600.0, clock: Callable[[], float] = time.time) -> None:
        self._clock = clock
        self._expires_at = clock() + ttl_seconds
        self._by_token: dict[str, str] = {}
        self._by_key: dict[tuple[str, str], str] = {}
        self._counters: dict[str, int] = {}

    @staticmethod
    def _key(ptype: str, value: str) -> tuple[str, str]:
        if ptype == "PERSON":
            return ptype, " ".join(fold(value)[0].split())
        if ptype == "PHONE":
            return ptype, re.sub(r"\D", "", value)
        return ptype, value.strip().lower()

    def _check_alive(self) -> None:
        if self._clock() > self._expires_at:
            self._by_token.clear()
            self._by_key.clear()
            raise VaultExpired("PII vault expired")

    def token_for(self, ptype: str, value: str) -> str:
        self._check_alive()
        key = self._key(ptype, value)
        if key in self._by_key:
            return self._by_key[key]
        n = self._counters.get(ptype, 0) + 1
        self._counters[ptype] = n
        token = f"<{ptype}_{n}>"
        self._by_key[key] = token
        self._by_token[token] = value
        return token

    def unmask(self, text: str) -> str:
        self._check_alive()
        return TOKEN_RE.sub(lambda m: self._by_token.get(m.group(), m.group()), text)

    def check_tokens(self, masked_input: str, output: str) -> TokenCheck:
        in_tokens = set(TOKEN_RE.findall(masked_input))
        out_tokens = set(TOKEN_RE.findall(output))
        return TokenCheck(missing=in_tokens - out_tokens, unknown={t for t in out_tokens if t not in self._by_token})

    def stats(self) -> dict[str, int]:
        return dict(self._counters)


class NullMasker:
    """No masking at all. Exists only so the experiments can measure what the PII layer prevents (E3 ablation)."""

    def detect(self, text: str) -> list[Span]:
        return []

    def mask(self, text: str, vault: "PIIVault") -> str:
        return text

    def assert_clean(self, text: str) -> None:
        return None
