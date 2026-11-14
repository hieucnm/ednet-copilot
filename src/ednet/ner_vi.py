"""Optional Vietnamese person-name detector built on underthesea (Apache-2.0, pip install underthesea).

Chosen because it is a popular repo, installs without torch, runs on CPU in well under a second for
short texts, and returns BIO-tagged entities. Measured limits (5 hand-written sentences, so indicative only):
finds diacritised names and titles ("PGS.TS Trần Minh Quang"), but misses lowercase/no-diacritic names,
mislabels some organisations as PER and some "Sinh viên <name>" spans as LOC. Therefore: PER only, at
least two tokens, and it is an *extra* layer behind the regex and directory detectors, not a replacement.
"""

from __future__ import annotations

from typing import Callable, Iterable

from .pii import Span

Tagged = Iterable[tuple]  # (token, pos, chunk, ner_tag)


def person_spans_from_bio(tagged: Tagged, text: str, min_words: int = 2) -> list[Span]:
    """Convert underthesea ner() output into character spans of PER entities (fail-soft on misalignment).

    underthesea tokens are words, so one token may hold several syllables ('Nguyễn Văn An'); the
    minimum length is therefore counted in whitespace-separated words of the final span.
    """
    spans: list[Span] = []
    cursor = 0
    cur_tokens: list[str] = []
    cur_start: int | None = None
    cur_end = 0
    cur_type: str | None = None

    def flush() -> None:
        nonlocal cur_tokens, cur_start, cur_type
        if cur_type == "PER" and cur_start is not None and len(text[cur_start:cur_end].split()) >= min_words:
            spans.append(Span(cur_start, cur_end, "PERSON", text[cur_start:cur_end]))
        cur_tokens, cur_start, cur_type = [], None, None

    for item in tagged:
        token, tag = item[0], item[-1]
        pos = text.find(token, cursor)
        if pos < 0:  # tokenizer rewrote the token: skip rather than guess offsets
            flush()
            continue
        cursor = pos + len(token)
        if tag.startswith("B-"):
            flush()
            cur_tokens, cur_start, cur_end, cur_type = [token], pos, cursor, tag[2:]
        elif tag.startswith("I-") and cur_type == tag[2:]:
            cur_tokens.append(token)
            cur_end = cursor
        else:
            flush()
    flush()
    return spans


def underthesea_person_detector(min_words: int = 2) -> Callable[[str], list[Span]]:
    """Return a detector usable as ``PIIMasker(extra_detectors=[...])``. Imports underthesea lazily."""

    def detect(text: str) -> list[Span]:
        from underthesea import ner  # lazy import

        return person_spans_from_bio(ner(text), text, min_words)

    return detect
