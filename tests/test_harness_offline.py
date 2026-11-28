import json
import re

from ednet import harness
from ednet.wiring import build_system
from ednet.scenario import generate, write_scenario
from support import ScriptedProvider, oracle_judge


def generic(req):
    s = req.system
    if "fact-checking judge" in s:
        return oracle_judge(req)
    if "atomic" in s:
        return json.dumps(["a claim"])
    if "Education Management Agent" in s:
        if "STEP 1" not in req.user:
            return json.dumps({"plan": "search", "action": {"tool": "search_documents", "args": {"query": "pending deliverables"}}})
        return json.dumps({"final": {"answer": "I could not find it; not stated.", "citations": ["minutes_M1"]}})
    if "answers questions" in s:
        return json.dumps({"answer": "not stated", "citations": []})
    return json.dumps({"minutes_markdown": "# m", "decisions": [], "commitments": []})


def make(tmp_path):
    write_scenario(generate(7), tmp_path / "data")
    return build_system(tmp_path / "data", tmp_path / "runs", env_path=tmp_path / "none.env", offline_embed=True, provider=ScriptedProvider(default=generic))


def test_e1_runs_every_configuration_and_logs_costs(tmp_path, capsys):
    sys_ = make(tmp_path)
    sys_.retriever.build_vectors()
    harness.e1(sys_, runs=1, configs=harness.CONFIGS, limit=3, out_dir=tmp_path / "out", judge_extra=[])
    rows = [json.loads(line) for line in (tmp_path / "out" / "e1.jsonl").read_text().splitlines()]
    assert {r["config"] for r in rows} == set(harness.CONFIGS) | {"F1"}  # F1 = document drafting through the minutes workflow
    rows = [r for r in rows if r["config"] != "F1"]
    assert len(rows) == 15
    assert all(r["error"] is None for r in rows)
    assert (tmp_path / "runs" / "spend.json").exists() and sys_.ledger.total > 0
    assert "C3" in capsys.readouterr().out


def test_e2_oracle_judge_scores_the_claim_bank(tmp_path, capsys):
    sys_ = make(tmp_path)
    harness.e2(sys_, ["M1"], [], limit=60, out_dir=tmp_path / "out")
    rows = [json.loads(line) for line in (tmp_path / "out" / "e2.jsonl").read_text().splitlines()]
    assert len(rows) == 60
    wrong = [r for r in rows if r["gold"] != r["pred"]]
    # the oracle only compares dates and names on one line, so the status/KPI kinds can differ; the core kinds must not
    assert all(r["kind"] not in {"commitment", "wrong_date", "fabricated"} for r in wrong)


def test_spend_is_persisted_across_processes(tmp_path):
    a = make(tmp_path)
    a.llm.complete(a.roles.agent, "s", "u", label="x")
    spent = a.ledger.total
    b = make(tmp_path)
    assert b.ledger.total == spent > 0


def test_every_row_records_what_is_needed_to_analyse_it(tmp_path):
    from ednet import analysis

    sys_ = make(tmp_path)
    sys_.retriever.build_vectors()
    harness.e1(sys_, runs=2, configs=["C1", "C2", "C3"], limit=4, out_dir=tmp_path / "out", judge_extra=[])
    rows = [r for r in analysis.load([str(tmp_path / "out" / "e1.jsonl")]) if r["config"] != "F1"]
    assert len(rows) == 3 * 4 * 2
    need = {"citations", "hedged", "false_refusal", "lang_ok", "src_langs", "cache_hits", "info", "latency_s"}
    assert all(need <= set(r) for r in rows)
    assert all({"scorer", "git", "data", "seed", "pii", "retrieval", "agent"} <= set(r["info"]) for r in rows)
    agent_rows = [r for r in rows if r["config"] in {"C2", "C3"}]
    assert all("trace" in r and "docs_seen" in r for r in agent_rows) and any(r["docs_seen"] for r in agent_rows)
    assert all(step["tool"] != "list_commitments" for row in agent_rows for step in row["trace"])  # the E1 tool set has no ledger
    text = analysis.report_e1(rows, str(tmp_path / "data"), ["C2", "C3"])
    assert "bootstrap" in text and "Paired difference" in text and "retr. recall" in text


def test_bootstrap_interval_reflects_the_number_of_tasks():
    from ednet.analysis import boot_ci

    few = boot_ci([1, 0, 1, 1, 0, 1])
    many = boot_ci([1, 0, 1, 1, 0, 1] * 20)
    assert few[0] == many[0] and (few[2] - few[1]) > (many[2] - many[1])


def test_retrieval_off_and_pii_off_are_switches_not_forks(tmp_path):
    sys_ = make(tmp_path)
    sys_.retriever.build_vectors()
    harness.RETRIEVAL[0] = "bm25"
    try:
        harness.e1(sys_, runs=1, configs=["C1"], limit=2, out_dir=tmp_path / "out", judge_extra=[])
    finally:
        harness.RETRIEVAL[0] = "hybrid"
    rows = [json.loads(line) for line in (tmp_path / "out" / "e1.jsonl").read_text().splitlines()]
    assert all(r["info"]["retrieval"] == "bm25" for r in rows)


def test_generation_tasks_are_scored_on_facts_structure_and_rouge(tmp_path):
    from ednet.scoring import rouge_l

    assert rouge_l("the committee approved the plan", "the committee approved the plan") == 1.0
    assert 0 < rouge_l("committee approved", "the committee approved the plan") < 1
    sys_ = make(tmp_path)
    sys_.retriever.build_vectors()
    harness.e1(sys_, runs=1, configs=["C1"], limit=2, out_dir=tmp_path / "out", judge_extra=[], types=["generation"])
    rows = [json.loads(line) for line in (tmp_path / "out" / "e1.jsonl").read_text().splitlines()]
    assert {r["config"] for r in rows} == {"F1"} and len(rows) == 2
    r = rows[0]
    assert {"commit_f1", "structure_ok", "disclosure_ok", "rouge_l", "checklist_blocked"} <= set(r) and r["error"] is None
    assert r["disclosure_ok"] and not r["structure_ok"]  # the scripted model ignores the template, and the checklist sees it
