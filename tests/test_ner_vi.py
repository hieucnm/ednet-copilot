import pytest

from ednet.ner_vi import person_spans_from_bio, underthesea_person_detector
from ednet.pii import PIIMasker, PIIVault, Span


def test_bio_conversion_keeps_only_multi_token_persons():
    text = "Ông Nguyễn Văn An gặp Hà Nội và Intel."
    tagged = [
        ("Ông", "N", "B-NP", "O"), ("Nguyễn", "Np", "B-NP", "B-PER"), ("Văn", "Np", "I-NP", "I-PER"), ("An", "Np", "I-NP", "I-PER"),
        ("gặp", "V", "B-VP", "O"), ("Hà", "Np", "B-NP", "B-LOC"), ("Nội", "Np", "I-NP", "I-LOC"),
        ("và", "C", "O", "O"), ("Intel", "Np", "B-NP", "B-PER"), (".", "CH", "O", "O"),
    ]
    spans = person_spans_from_bio(tagged, text)
    assert [(s.text, s.type) for s in spans] == [("Nguyễn Văn An", "PERSON")]  # LOC ignored, 1-token PER ignored


def test_multi_syllable_single_token_counts_as_multiple_words():
    text = "ông Nguyễn Văn An ký"
    tagged = [("ông", "N", "B-NP", "O"), ("Nguyễn Văn An", "Np", "B-NP", "B-PER"), ("ký", "V", "B-VP", "O")]
    assert [s.text for s in person_spans_from_bio(tagged, text)] == ["Nguyễn Văn An"]


def test_misaligned_tokens_fail_soft():
    spans = person_spans_from_bio([("Zzz", "N", "B-NP", "B-PER"), ("Yyy", "N", "I-NP", "I-PER")], "no such tokens here")
    assert spans == []


def test_extra_detector_feeds_masker_and_wins_overlap_rules():
    fake = lambda text: [Span(0, 8, "PERSON", text[:8])] if text.startswith("Lê Thị H") else []
    m = PIIMasker(extra_detectors=[fake])
    v = PIIVault()
    assert m.mask("Lê Thị Hồng gửi mail a@x.org", v) == "<PERSON_1>ồng gửi mail <EMAIL_1>"  # span is whatever the detector says


def test_real_underthesea_finds_diacritised_names():
    pytest.importorskip("underthesea")
    det = underthesea_person_detector()
    text = "Cuộc họp do bà Lê Thị Hồng Nhung chủ trì, liên hệ ông Nguyễn Văn An."
    names = {s.text for s in det(text)}
    assert "Lê Thị Hồng Nhung" in names and "Nguyễn Văn An" in names
    m = PIIMasker(extra_detectors=[det])
    out = m.mask(text, PIIVault())
    assert "Nhung" not in out and "<PERSON_1>" in out and "<PERSON_2>" in out
