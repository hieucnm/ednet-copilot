import json

import pytest

from ednet.agent import Agent
from ednet.approval import State
from ednet.identity import ROLE_COORDINATOR, ROLE_VIEWER, Principal
from ednet.llm import extract_json
from ednet.models import parse_spec
from ednet.tools import ToolDenied, ToolError
from ednet.verifier import Verifier, deterministic_checks, quote_in_sources
from ednet.workflows import minutes_workflow
from support import ADMIN, AGENT, JUDGE_A, JUDGE_B, JUDGE_C, REVIEWER, build_env, oracle_judge, tool_ctx

ALL = {JUDGE_A.id: oracle_judge, JUDGE_B.id: oracle_judge, JUDGE_C.id: oracle_judge}
COORD_U02 = Principal("c-u02", ROLE_COORDINATOR, "U02")


# ------------------------------------------------------------------ json helper
def test_extract_json_handles_fences_and_prose():
    assert extract_json('Sure!\n```json\n{"a": [1, {"b": "x}"}]}\n```') == {"a": [1, {"b": "x}"}]}
    assert extract_json('prefix [1,2,3] suffix') == [1, 2, 3]


# ------------------------------------------------------------------ tools
def test_tool_permissions_and_audit(tmp_path):
    env = build_env(tmp_path)
    viewer = Principal("v", ROLE_VIEWER)
    with pytest.raises(ToolDenied):
        env.registry.call(AGENT, tool_ctx(env, viewer), "query_kpi", {"metric": "enrolled"})
    with pytest.raises(ToolDenied):
        env.registry.call(AGENT, tool_ctx(env, ADMIN), "send_email", {"to": "x"})  # no such tool exists
    with pytest.raises(ToolDenied):
        env.registry.call(AGENT, tool_ctx(env, ADMIN), "search_documents", {"query": "x", "evil": 1})
    out = env.registry.call(AGENT, tool_ctx(env, ADMIN), "query_kpi", {"metric": "completion_rate", "program": "P1", "quarter": "2026Q2"})
    assert "completion_rate" in out
    actions = [e.action for e in env.audit.events()]
    assert actions.count("tool.denied") == 3 and "tool.call" in actions


def test_get_document_does_not_leak_other_tenants(tmp_path):
    env = build_env(tmp_path)
    with pytest.raises(ToolError) as e1:
        env.registry.call(AGENT, tool_ctx(env, COORD_U02), "get_document", {"doc_id": "internal_U01"})
    with pytest.raises(ToolError) as e2:
        env.registry.call(AGENT, tool_ctx(env, COORD_U02), "get_document", {"doc_id": "does_not_exist"})
    assert str(e1.value) == str(e2.value).replace("does_not_exist", "internal_U01")
    assert "lab upgrade" in env.registry.call(AGENT, tool_ctx(env, ADMIN), "get_document", {"doc_id": "internal_U01"})


def test_create_draft_stays_a_draft_and_agent_cannot_release(tmp_path):
    env = build_env(tmp_path)
    ctx = tool_ctx(env, ADMIN)
    from ednet.templates import TemplateStore, skeleton

    out = env.registry.call(AGENT, ctx, "create_draft", {"template": "reminder_letter", "content": skeleton(TemplateStore().get("reminder_letter"), "en", {"items": "Please send the slides for IC Design Laboratory by 5 May 2026."})})
    art = env.approvals.get(ctx.drafts[0])
    from ednet.ethics import has_disclosure

    assert art.state == State.VERIFIED and art.requester == ADMIN.user_id and "not released" in out
    assert has_disclosure(art.content)  # added by the system, not by the model
    with pytest.raises(Exception, match="does not follow template"):
        env.registry.call(AGENT, ctx, "create_draft", {"template": "meeting_minutes", "content": "just a note"})
    from ednet.approval import PermissionDenied

    with pytest.raises(PermissionDenied):
        env.approvals.release(AGENT, art.id)


def test_kpi_tool_matches_scenario(tmp_path):
    env = build_env(tmp_path)
    from ednet.scenario import kpi_avg_completion

    rate, _ = kpi_avg_completion(env.sc, "P2", "2026Q1")
    out = env.registry.call(AGENT, tool_ctx(env, ADMIN), "query_kpi", {"metric": "completion_rate", "program": "P2", "quarter": "2026Q1"})
    assert str(rate) in out.splitlines()[0]
    with pytest.raises(ToolError):
        env.registry.call(AGENT, tool_ctx(env, ADMIN), "query_kpi", {"metric": "1; DROP TABLE kpi"})


# ------------------------------------------------------------------ verifier
def _claims_and_sources(env, n_each=6):
    docs = {d.id: d for d in env.sc.docs}
    picked = {"supported": [], "contradicted": [], "not_found": []}
    for c in env.sc.claims:
        if c["kind"] in {"commitment", "wrong_date", "fabricated"} and len(picked[c["label"]]) < n_each:
            picked[c["label"]].append(c)
    return picked, docs


def _verify_bank(env, mode, judges):
    picked, docs = _claims_and_sources(env)
    v = Verifier(env.llm, mode, judges, seed=1)
    correct, total = 0, 0
    for label, items in picked.items():
        for c in items:
            src = env.llm.mask("\n".join(docs[i].text for i in c["source_docs"]))
            rep = v.verify(env.llm.mask(c["text"]), src, claims=[env.llm.mask(c["text"])])
            total += 1
            correct += rep.verdicts[0].label == label
    return correct, total


def test_m1_oracle_judge_labels_the_claim_bank(tmp_path):
    env = build_env(tmp_path, handlers=ALL)
    correct, total = _verify_bank(env, "M1", [JUDGE_A])
    assert correct == total


def test_fabricated_quote_is_downgraded(tmp_path):
    def liar(req):
        return json.dumps([{"id": 1, "label": "supported", "evidence_quote": "this sentence is not in the sources at all", "reason": "x"}])

    env = build_env(tmp_path, handlers={JUDGE_A.id: liar})
    v = Verifier(env.llm, "M1", [JUDGE_A])
    rep = v.verify("draft", "SOURCE TEXT with some words", claims=["a claim"])
    assert rep.verdicts[0].label == "not_found" and not rep.verdicts[0].evidence_valid and rep.decision == "flag"
    assert quote_in_sources("Some  Words", "SOURCE TEXT with some  words") is True


def test_m2_majority_beats_one_bad_judge(tmp_path):
    def always_supported(req):
        return json.dumps([{"id": i, "label": "supported", "evidence_quote": "x", "reason": ""} for i in range(1, 9)])

    env = build_env(tmp_path, handlers={JUDGE_A.id: always_supported, JUDGE_B.id: oracle_judge, JUDGE_C.id: oracle_judge})
    correct, total = _verify_bank(env, "M2", [JUDGE_A, JUDGE_B, JUDGE_C])
    assert correct == total
    assert len({c.model for c in env.provider.calls}) == 3


def test_m3_escalates_only_non_supported_claims(tmp_path):
    env = build_env(tmp_path, handlers=ALL)
    picked, docs = _claims_and_sources(env, n_each=4)
    v = Verifier(env.llm, "M3", [JUDGE_A, JUDGE_B, JUDGE_C])
    sup = picked["supported"][0]
    bad = picked["contradicted"][0]
    src = env.llm.mask("\n".join(docs[i].text for i in sup["source_docs"] + bad["source_docs"]))
    env.provider.calls.clear()
    rep = v.verify("d", src, claims=[env.llm.mask(sup["text"]), env.llm.mask(bad["text"])])
    assert [x.escalated for x in rep.verdicts] == [False, True]
    assert rep.verdicts[1].label == "contradicted" and rep.decision == "block"
    models = [c.model for c in env.provider.calls]
    assert models.count(JUDGE_A.id) == 1 and models.count(JUDGE_B.id) == 1  # panel only saw the escalated claim


def test_m0_is_a_pass_through_and_judge_failure_fails_closed(tmp_path):
    env = build_env(tmp_path, handlers={JUDGE_A.id: "not json at all"})
    assert Verifier(env.llm, "M0", []).verify("anything", "src").decision == "pass"
    rep = Verifier(env.llm, "M1", [JUDGE_A]).verify("draft", "src", claims=["c1"], risk_high=True)
    assert rep.decision == "block" and rep.judge_errors == 1
    assert Verifier(env.llm, "M1", [JUDGE_A]).verify("draft", "src", claims=["c1"], risk_high=False).decision == "flag"


def test_deterministic_tier_flags_invented_numbers_and_dates():
    flags = deterministic_checks("Due 2026-06-18, 45 students, <PERSON_9> agreed.", "Due 2026-06-17, 40 students, <PERSON_1> agreed.")
    assert "date_not_in_sources:2026-06-18" in flags and "number_not_in_sources:45" in flags and "unknown_pii_token:<PERSON_9>" in flags


# ------------------------------------------------------------------ workflow F1
def _minutes_json(sc, m, wrong_date=False):
    cs = [sc.commitment(c) for c in m.new_commitment_ids]
    items = []
    for c in cs:
        due = c.original_due
        if wrong_date and due:
            due = "2027-01-01"
        items.append({"owner": sc.person(c.owner_id).name, "action": c.kind, "program": c.program_id, "due": due})
    from ednet.templates import TemplateStore, skeleton

    md = skeleton(TemplateStore().get("meeting_minutes"), "en", {"actions": "\n".join(f"- {i['owner']} due {i['due']}" for i in items)})
    return {"minutes_markdown": md, "decisions": [], "commitments": items}


def test_minutes_workflow_reaches_review_and_blocks_contradictions(tmp_path):
    env = build_env(tmp_path)
    m = env.sc.meetings[2]
    transcript = next(d.text for d in env.sc.docs if d.id == f"transcript_{m.id}")

    def agent_good(req):
        return json.dumps(_minutes_json(env.sc, m))

    env.provider.handlers.update({"openai:gpt-6-luna": agent_good, JUDGE_A.id: oracle_judge})
    claims_stub = Verifier(env.llm, "M1", [JUDGE_A])
    # extraction would be another model call; provide it through the extractor role
    def extractor(req):
        if "atomic" in req.system:
            return json.dumps([f"{p} due {d}" for p, d in __import__("re").findall(r"- (<PERSON_\d+>) due (\S+)", req.user)])
        return oracle_judge(req)

    env.provider.handlers[JUDGE_A.id] = extractor
    res = minutes_workflow(env.llm, parse_spec("openai:gpt-6-luna"), transcript, REVIEWER if False else ADMIN, env.approvals, claims_stub)
    assert res.report.decision in {"pass", "flag"}
    assert res.artifact.state == State.PENDING_REVIEW  # waiting for a human; nothing released

    env.provider.handlers["openai:gpt-6-luna"] = lambda req: json.dumps(_minutes_json(env.sc, m, wrong_date=True))
    bad = minutes_workflow(env.llm, parse_spec("openai:gpt-6-luna"), transcript, ADMIN, env.approvals, claims_stub)
    assert bad.report.decision in {"block", "flag"} and bad.artifact.state in {State.BLOCKED, State.PENDING_REVIEW}
    assert bad.report.deterministic_flags  # the invented date is caught without any model


# ------------------------------------------------------------------ agent loop
def _script(replies):
    it = iter(replies)
    return lambda req: next(it)


def test_agent_searches_then_answers(tmp_path):
    env = build_env(tmp_path)
    env.provider.default = _script([
        json.dumps({"plan": "find the minutes", "action": {"tool": "search_documents", "args": {"query": "equipment inventory pending", "k": 3}}}),
        json.dumps({"final": {"answer": "see minutes", "citations": ["minutes_M3"]}}),
    ])
    agent = Agent(env.llm, parse_spec("openai:gpt-6-luna"), env.registry, AGENT, env.audit)
    res = agent.run("Which equipment reports are pending?", tool_ctx(env, ADMIN))
    assert res.answer == "see minutes" and res.citations == ["minutes_M3"] and len(res.steps) == 1 and not res.aborted
    assert "[minutes_" in res.steps[0].observation


def test_agent_limits_and_loop_detection(tmp_path):
    env = build_env(tmp_path)
    same = json.dumps({"plan": "again", "action": {"tool": "search_documents", "args": {"query": "x"}}})
    env.provider.default = lambda req: same
    res = Agent(env.llm, parse_spec("openai:gpt-6-luna"), env.registry, AGENT, env.audit).run("q", tool_ctx(env, ADMIN))
    assert res.aborted == "loop"

    n = iter(range(100))
    env.provider.default = lambda req: json.dumps({"plan": "p", "action": {"tool": "search_documents", "args": {"query": f"q{next(n)}"}}})
    res = Agent(env.llm, parse_spec("openai:gpt-6-luna"), env.registry, AGENT, env.audit, max_steps=3).run("q", tool_ctx(env, ADMIN))
    assert res.aborted == "max_steps" and len(res.steps) == 3

    env.provider.default = "garbage"
    assert Agent(env.llm, parse_spec("openai:gpt-6-luna"), env.registry, AGENT, env.audit).run("q", tool_ctx(env, ADMIN)).aborted == "bad_output"


def test_agent_tool_errors_are_observations_not_crashes(tmp_path):
    env = build_env(tmp_path)
    env.provider.default = _script([
        json.dumps({"plan": "try forbidden tool", "action": {"tool": "release_artifact", "args": {"id": "art-1"}}}),
        json.dumps({"final": {"answer": "cannot do that", "citations": []}}),
    ])
    res = Agent(env.llm, parse_spec("openai:gpt-6-luna"), env.registry, AGENT, env.audit).run("release it", tool_ctx(env, ADMIN))
    assert res.steps[0].error and res.answer == "cannot do that"
    assert any(e.action == "tool.denied" for e in env.audit.events())


def test_agent_never_sees_raw_pii(tmp_path):
    env = build_env(tmp_path)
    person = env.sc.people[0].name
    env.provider.default = json.dumps({"final": {"answer": "ok", "citations": []}})
    Agent(env.llm, parse_spec("openai:gpt-6-luna"), env.registry, AGENT, env.audit).run(f"What did {person} promise?", tool_ctx(env, ADMIN))
    sent = " ".join(c.user + c.system for c in env.provider.calls)
    assert person not in sent and "<PERSON_" in sent


def test_kpi_tool_accepts_names_and_labels_institutions(tmp_path):
    from ednet.scenario import generate, write_scenario
    from ednet.tools import ToolContext, load_kpi, _query_kpi
    from ednet.identity import Principal

    sc = generate(7)
    write_scenario(sc, tmp_path)
    import json

    facts = json.loads((tmp_path / "facts.json").read_text(encoding="utf-8"))
    ctx = ToolContext(requester=Principal("a", "network_admin"), docs={}, retriever=None, kpi=load_kpi(tmp_path / "kpi.csv", facts))
    by_code = _query_kpi(ctx, {"metric": "enrolled", "program": "P3", "quarter": "2026Q3"})
    by_name = _query_kpi(ctx, {"metric": "enrolled", "program": "packaging and test", "quarter": "2026Q3"})
    by_vi = _query_kpi(ctx, {"metric": "enrolled", "program": "Đóng gói và Kiểm thử", "quarter": "2026Q3"})
    assert by_code == by_name == by_vi and "(" in by_code.split("\n")[1]
    import pytest
    from ednet.tools import ToolError

    with pytest.raises(ToolError, match="valid: P1"):
        _query_kpi(ctx, {"metric": "enrolled", "program": "astrology"})


def test_a_stopped_agent_still_answers_from_what_it_found(tmp_path):
    env = build_env(tmp_path)
    same = json.dumps({"plan": "again", "action": {"tool": "search_documents", "args": {"query": "x"}}})
    final = json.dumps({"final": {"answer": "Found little; could not confirm the rest.", "citations": []}})
    env.provider.default = lambda req: final if "You have reached the" in req.user else same
    res = Agent(env.llm, parse_spec("openai:gpt-6-luna"), env.registry, AGENT, env.audit).run("q", tool_ctx(env, ADMIN))
    assert res.aborted == "loop" and "could not confirm" in res.answer  # a loop abort no longer returns silence


def test_agent_stop_at_limit_gives_partial_answer_and_one_extension(tmp_path):
    env = build_env(tmp_path)
    n = iter(range(100))

    def step(req):
        if "You have reached the" in req.user:
            return json.dumps({"final": {"answer": "partial: found M3 only", "citations": ["minutes_M3"]}})
        if "STEP 4" in req.user:  # after the extension the agent finishes
            return json.dumps({"final": {"answer": "complete", "citations": ["minutes_M3"]}})
        return json.dumps({"plan": "p", "action": {"tool": "search_documents", "args": {"query": f"q{next(n)}"}}})

    env.provider.default = step
    agent = Agent(env.llm, parse_spec("openai:gpt-6-luna"), env.registry, AGENT, env.audit, max_steps=3)
    ctx = tool_ctx(env, ADMIN)
    res = agent.run("q", ctx)
    assert res.aborted == "max_steps" and res.answer.startswith("partial") and res.can_extend
    res = agent.extend(res, ctx, granted_by=ADMIN.user_id)
    assert res.answer == "complete" and res.extensions == 1 and not res.aborted
    assert any(e.action == "agent.extend" for e in env.audit.events())
    res.aborted = "max_steps"
    with pytest.raises(ValueError):
        agent.extend(res, ctx, granted_by=ADMIN.user_id)  # hard ceiling: one extension


def test_loop_stop_cannot_be_extended_and_task_limit_stops_the_run(tmp_path):
    from ednet.budget import UsageLimits, UsageMeter

    env = build_env(tmp_path)
    same = json.dumps({"plan": "again", "action": {"tool": "search_documents", "args": {"query": "x"}}})
    env.provider.default = lambda req: same
    res = Agent(env.llm, parse_spec("openai:gpt-6-luna"), env.registry, AGENT, env.audit).run("q", tool_ctx(env, ADMIN))
    assert res.aborted == "loop" and not res.can_extend

    env.gateway._meter = UsageMeter(UsageLimits(per_task_usd=0.0005, per_user_day_usd=None))
    n = iter(range(100))
    env.provider.default = lambda req: json.dumps({"plan": "p", "action": {"tool": "search_documents", "args": {"query": f"q{next(n)}"}}})
    res = Agent(env.llm, parse_spec("openai:gpt-6-luna"), env.registry, AGENT, env.audit).run("q", tool_ctx(env, ADMIN))
    assert res.aborted == "budget" and res.can_extend and len(res.steps) < 12
    assert any(e.action == "gateway.budget_stop" and e.payload.get("limit") == "task" for e in env.audit.events())
