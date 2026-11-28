import pytest

from ednet.approval import ApprovalService, PermissionDenied, Risk, State, VerificationReport
from ednet.audit import AuditLog
from ednet.ethics import CRITERIA, add_disclosure, has_disclosure, run_checklist, strip_disclosure
from ednet.identity import ROLE_AGENT, ROLE_REVIEWER, ROLE_SYSTEM, Principal
from ednet.templates import BUILTIN, Section, Template, TemplateError, TemplateStore, check_structure, skeleton
from ednet.textutil import detect_lang
from ednet.wiring import disclosure_guard

MIN = next(t for t in BUILTIN if t.id == "meeting_minutes")


def test_builtin_library_covers_the_proposal_document_types():
    assert {"meeting_minutes", "document_summary", "curriculum_framework", "lecture_content", "collaboration_framework"} <= {t.id for t in BUILTIN}
    for t in BUILTIN:
        for lang in ("en", "vi"):
            assert check_structure(skeleton(t, lang), t) == []  # both languages satisfy the same template


def test_structure_check_finds_missing_and_reordered_sections():
    body = skeleton(MIN, "en")
    assert any("Decisions" in p for p in check_structure(body.replace("## Decisions", "## Notes"), MIN))
    parts = body.split("\n\n## ")
    assert "not in the template order" in " ".join(check_structure("\n\n## ".join([parts[0]] + parts[1:][::-1]), MIN))


def test_user_templates_are_validated_persisted_and_cannot_replace_builtin(tmp_path):
    store = TemplateStore(tmp_path / "t.json")
    t = Template("partner_update", "Partner update", "Monthly news for partners", "medium",
                 [Section("news", "News", "Tin tức"), Section("next_steps", "Next steps", "Bước tiếp theo")], 30, 300, builtin=False)
    store.create(t, author="coordinator:U02-1")
    again = TemplateStore(tmp_path / "t.json")
    assert again.get("partner_update").author == "coordinator:U02-1" and not again.get("partner_update").builtin
    with pytest.raises(TemplateError):
        again.create(Template("meeting_minutes", "x", "", "low", [Section("a", "A", "A")], 20, 100), author="x")
    with pytest.raises(TemplateError):
        again.create(Template("Bad Id", "x", "", "low", [Section("a", "A", "A")], 20, 100), author="x")
    with pytest.raises(TemplateError):
        again.delete("meeting_minutes")
    again.delete("partner_update")
    assert "partner_update" not in {x.id for x in TemplateStore(tmp_path / "t.json").all()}


def test_disclosure_is_added_by_code_and_release_is_refused_without_it():
    d = add_disclosure("## Summary\nok", "openai:gpt-6-luna", "document_summary", "vi")
    assert has_disclosure(d) and "Bản nháp do AI soạn" in d and add_disclosure(d, "m", "t", "vi") == d
    assert not has_disclosure(strip_disclosure(d))
    svc = ApprovalService(AuditLog(), release_guard=disclosure_guard)
    art = svc.create_draft(Principal("agent", ROLE_AGENT), strip_disclosure(d), Risk.LOW, requester_id="u1")
    svc.record_verification(Principal("system", ROLE_SYSTEM), art.id, VerificationReport("pass", []))
    with pytest.raises(PermissionDenied, match="disclosure"):
        svc.release(Principal("rev", ROLE_REVIEWER), art.id)


def test_checklist_covers_proposal_and_agentic_criteria():
    ids = [c.id for c in CRITERIA]
    assert ids == [f"EC-{i:02d}" for i in range(1, 12)]
    assert {c.origin for c in CRITERIA} == {"proposal", "agentic"}
    good = add_disclosure(skeleton(MIN, "en", {"agenda": "The committee reviewed the shared courses and the laboratory plan for the next term."}), "m", MIN.id, "en")
    res = run_checklist(good, template=MIN, lang="en", sources="The committee reviewed things.", known_docs={"minutes_M1"})
    assert not res.blocked and {i.id for i in res.items if i.status == "fail"} == set()
    bad = strip_disclosure(good) + "\nCall +84 912 345 678 or see ![x](https://e.example/a.png) and [minutes_M99]."
    res = run_checklist(bad, template=MIN, lang="en", sources="no contacts", known_docs={"minutes_M1"})
    fails = {i.id for i in res.items if i.status == "fail"}
    assert {"EC-06", "EC-07", "EC-09", "EC-10"} <= fails and res.blocked


def test_language_detection_is_not_fooled_by_vietnamese_names():
    assert detect_lang("Huỳnh Hoài Mai will send the updated roster to Đặng Ngọc Hải before the meeting.") == "en"
    assert detect_lang("Ông Nam sẽ gửi danh sách cho các trường trong tuần này.") == "vi"


def test_ethics_audit_runs_on_the_scenario():
    from ednet.ethics_audit import build_corpus, run, summarize

    items = build_corpus("data/mstn")
    rows = run(items, {p for p in ["kpi"]} | {r["citations"][0] for r in items if r["kind"] == "near_real_citation"})
    s = summarize(rows)
    assert s["clean_drafts_with_any_alarm"] == 0 and s["violating_drafts_blocked_or_flagged"] == s["violating_drafts"] - sum(
        1 for r in rows if r["kind"].startswith("hard_") and not set(r["fired"]) & set(r["expect"]))


def test_kpi_catalog_is_computed_by_code_with_targets(tmp_path):
    import json

    from ednet.analytics import CATALOG, compute, overview_text
    from ednet.tools import load_kpi

    facts = json.loads(open("data/mstn/facts.json", encoding="utf-8").read())
    conn = load_kpi("data/mstn/kpi.csv", facts)
    r = compute(conn, facts, facts["as_of"], "2026Q2")
    by = {x["id"]: x for x in r["kpis"]}
    enr, comp = conn.execute("SELECT SUM(enrolled), SUM(completed) FROM kpi WHERE quarter='2026Q2'").fetchone()
    assert abs(by["K01"]["value"] - round(100 * comp / enr, 2)) < 1e-9
    assert by["K05"]["value"] == sum(1 for c in facts["commitments"] if c["status"] == "open" and c["due"] and c["due"] < facts["as_of"])
    assert by["K06"]["status"] == "no data" and len(r["kpis"]) == len(CATALOG)
    assert "target" in overview_text(r) and "K07" in overview_text(r, "vi")


def test_retention_purge_only_removes_an_old_cache(tmp_path):
    import os
    import time

    from ednet.governance import purge_cache

    p = tmp_path / "llm_cache.json"
    p.write_text("{}")
    assert not purge_cache(tmp_path, 30)
    old = time.time() - 40 * 86400
    os.utime(p, (old, old))
    assert purge_cache(tmp_path, 30) and not p.exists()
