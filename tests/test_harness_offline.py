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
    assert {r["config"] for r in rows} == set(harness.CONFIGS) and len(rows) == 15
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
