import importlib.util
import json
from pathlib import Path

from ednet.identity import Principal
from ednet.pack import Pack, load_pack
from ednet.textutil import contains_fold, numbers_in, parse_dates
from ednet.wiring import build_system

spec = importlib.util.spec_from_file_location("uni_generate", Path("packs/uni/generate.py"))
uni = importlib.util.module_from_spec(spec)
spec.loader.exec_module(uni)


def test_pack_two_gold_is_consistent_with_its_documents(tmp_path):
    import subprocess
    import sys

    subprocess.run([sys.executable, "packs/uni/generate.py", "--seed", "11", "--out", str(tmp_path)], check=True, capture_output=True)
    docs = {p.stem: p.read_text(encoding="utf-8") for p in (tmp_path / "corpus").glob("*.md")}
    tasks = json.loads((tmp_path / "tasks.json").read_text(encoding="utf-8"))
    assert {t["type"] for t in tasks} == {"single_doc", "multi_doc", "kpi", "unanswerable"}
    for t in tasks:
        g = t["gold"]
        if not g["answerable"] or t["type"] == "kpi":
            continue
        src = "\n".join(docs[s] for s in g["sources"])
        for d in g.get("dates", []):
            assert d in parse_dates(src), t["id"]
        if t["type"] == "single_doc":
            nums = numbers_in(src)
            assert all(any(float(x.rstrip("%")) == v for x in nums) for v in g.get("numbers", [])), t["id"]
            assert all(contains_fold(src, p) for p in g.get("people", [])), t["id"]
    assert load_pack(tmp_path).name == "uni" and "most recent notice" in load_pack(tmp_path).addendum


def test_pack_two_runs_on_the_unchanged_core(tmp_path):
    import subprocess
    import sys

    subprocess.run([sys.executable, "packs/uni/generate.py", "--out", str(tmp_path)], check=True, capture_output=True)
    s = build_system(tmp_path, tmp_path / "runs", env_path="/nonexistent", offline_embed=True)
    s.retriever.build_vectors()
    hits = s.retriever.search("late payment fee per week", Principal("a", "network_admin"), k=3)
    assert any(h.chunk.doc_id in {"reg_tuition", "notice_N4"} for h in hits)
    person = s.facts["people"][-1]
    assert person["phone"] not in s.llm.mask(f"call {person['phone']} or {person['email']}")  # the PII layer works on the new pack without changes


def test_pack_prompt_escapes_braces_for_templates():
    p = Pack("x", addendum="use {braces}")
    assert "{{braces}}" in p.prompt("base {tools}", template=True)
    assert p.prompt("base").endswith("use {braces}")
    assert Pack().prompt("base {tools}", template=True) == "base {tools}"
    assert (p.prompt("tools: {tools}", template=True)).format(tools="T").endswith("use {braces}")
