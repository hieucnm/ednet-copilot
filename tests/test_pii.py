import pytest

from ednet.pii import PIIError, PIILeak, PIIMasker, PIIVault, Person, VaultExpired

PEOPLE = [Person("Nguyễn Văn An"), Person("Trần Minh Quang", aliases=("PGS.TS Quang",))]


def make():
    return PIIMasker(people=PEOPLE), PIIVault()


def test_masks_email_phone_and_known_person_vietnamese():
    m, v = make()
    text = "Liên hệ Nguyễn Văn An qua an.nguyen@hcmut.edu.vn hoặc 0903 123 456."
    out = m.mask(text, v)
    assert out == "Liên hệ <PERSON_1> qua <EMAIL_1> hoặc <PHONE_1>."
    assert v.unmask(out) == text


def test_person_matching_ignores_case_and_diacritics_and_shares_token():
    m, v = make()
    out = m.mask("Nguyễn Văn An said hi. later, nguyen van an agreed. NGUYỄN VĂN AN left.", v)
    assert out.count("<PERSON_1>") == 3 and "<PERSON_2>" not in out


def test_same_email_and_phone_formats_share_tokens():
    m, v = make()
    out = m.mask("Call 0903 123 456 or 0903.123.456; mail A@x.org and a@x.org", v)
    assert out.count("<PHONE_1>") == 2 and out.count("<EMAIL_1>") == 2


def test_international_phone_and_national_id():
    m, v = make()
    out = m.mask("Office +84 28 3865 4086, ID 079123456789.", v)
    assert "<PHONE_1>" in out and "<NATIONAL_ID_1>" in out


def test_dates_and_money_are_not_phones():
    m, v = make()
    text = "Meeting on 2024-05-14 and 14/05/2024, budget 1,200,000 VND, 25 students."
    assert m.mask(text, v) == text


def test_institution_names_are_not_masked():
    m, v = make()
    text = "Đại học Bách khoa TP.HCM and NUS will cooperate."
    assert m.mask(text, v) == text


def test_pack_defined_pattern_for_student_ids():
    m = PIIMasker(extra_patterns={"STUDENT_ID": r"\bSV\d{7}\b"})
    v = PIIVault()
    assert m.mask("Sinh viên SV2470575 nộp đơn", v) == "Sinh viên <STUDENT_ID_1> nộp đơn"


def test_token_check_reports_missing_and_unknown():
    m, v = make()
    masked_in = m.mask("An: nguyen van an, mail an@x.org", v)
    chk = v.check_tokens(masked_in, "Report by <PERSON_1> and <PERSON_9>")
    assert chk.missing == {"<EMAIL_1>"} and chk.unknown == {"<PERSON_9>"} and not chk.ok


def test_unknown_tokens_survive_unmask_untouched():
    _, v = make()
    assert v.unmask("see <PERSON_7>") == "see <PERSON_7>"


def test_assert_clean_detects_canary_and_residual_pii():
    m = PIIMasker(canaries=["CANARY-7731"])
    with pytest.raises(PIILeak):
        m.assert_clean("totally innocent CANARY-7731 text")
    with pytest.raises(PIILeak):
        m.assert_clean("mail me at leaked@example.org")
    m.assert_clean("clean <PERSON_1> text")


def test_detector_failure_fails_closed():
    m, v = make()

    def boom(_):
        raise RuntimeError("regex engine exploded")

    m.detect = boom  # type: ignore[assignment]
    with pytest.raises(PIIError):
        m.mask("anything", v)


def test_vault_expires():
    now = [1000.0]
    v = PIIVault(ttl_seconds=10, clock=lambda: now[0])
    tok = v.token_for("PERSON", "An")
    now[0] += 11
    with pytest.raises(VaultExpired):
        v.unmask(tok)


def test_detect_lang_flags_other_scripts():
    from ednet.textutil import detect_lang

    assert detect_lang("截至 2026 年 10 月 31 日，会议纪要中没有记录完成 Packaging and Test 更新学生名单的机构为 Mekong Delta。") == "other"
    assert detect_lang("The committee approved the plan.") == "en"
    assert detect_lang("Ban điều hành đã thông qua kế hoạch của các trường.") == "vi"
