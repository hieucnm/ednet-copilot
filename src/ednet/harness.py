"""Experiment harness: pilot, E1 (agent vs workflow vs long-context), E2 (verifier modes on the claim bank).

    python -m ednet.harness pilot            # small, cheap smoke run; prints real token usage and cost
    python -m ednet.harness e1 --runs 3      # configs C0, C0b, C1, C2, C3 over the QA-type tasks
    python -m ednet.harness e2 --modes M1 M2 M3

Every call goes through the gateway (mask, resource limits, cache, audit). With LLM_CACHE_MODE=record every
call is stored, so an interrupted experiment can be started again with the same command: rows already written
are skipped and recorded calls replay for free. Each repeated run has its own cache namespace, so run 2 is a new
sample, not a replay of run 1. Within a run, C3 replays the agent trajectory of C2 (same requests), so C3 - C2 is the
effect of the verifier alone on the same answers. Results are JSONL under runs/<experiment>/.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import random
import time
from collections import defaultdict
from pathlib import Path
from statistics import mean, pstdev

from .agent import AGENT_SYSTEM, Agent
from .budget import BudgetExceeded, UsageLimits
from .gateway import cache_namespace
from .identity import ROLE_NETWORK_ADMIN, Principal
from .llm import BadModelOutput
from .models import ModelRoles, parse_spec
from .retrieval import Retriever
from .pii import NullMasker
from .textutil import detect_lang
from .scoring import SCORER_VERSION, is_hedge, confusion, score_answer, score_minutes
from .tools import ToolContext
from .verifier import Verifier
from .wiring import System, build_system
from .workflows import ANSWER_MAX_TOKENS, QA_SYSTEM, minutes_workflow, qa_workflow

ADMIN = Principal("admin-eval", ROLE_NETWORK_ADMIN)
QA_TYPES = {"single_doc", "multi_doc", "kpi", "multi_step", "unanswerable", "knowledge"}
CONFIGS = ["C0", "C0b", "C1", "C2", "C3"]


def _tasks(sys_: System) -> list[dict]:
    return json.loads((sys_.data_dir / "tasks.json").read_text(encoding="utf-8"))


def _claims(sys_: System) -> list[dict]:
    return json.loads((sys_.data_dir / "claims.json").read_text(encoding="utf-8"))


def _judges(roles: ModelRoles, extra: list[str]) -> list:
    return [roles.judge] + [parse_spec(s) for s in extra]


# ---------------------------------------------------------------------------- E1 configurations
def run_c0(sys_: System, task: dict) -> tuple[str, list[str], dict]:
    """One call, no documents (the proposal-era baseline). Expected to lose: it has no access to the network's data."""
    out = sys_.llm.complete_json(sys_.roles.agent, sys_.pack.prompt(QA_SYSTEM), f"QUESTION: {sys_.llm.mask(task['question'])}", max_tokens=ANSWER_MAX_TOKENS, label="e1.c0")
    return _answer(out)


def run_c0b(sys_: System, task: dict) -> tuple[str, list[str], dict]:
    """Long-context: the whole network corpus in the prompt (the strong simple baseline)."""
    block = "\n".join(f"<source id=\"{d.id}\">\n{sys_.llm.mask(d.text)}\n</source>" for d in sys_.docs.values() if d.scope == "network")
    out = sys_.llm.complete_json(sys_.roles.agent, sys_.pack.prompt(QA_SYSTEM), f"{block}\n\nQUESTION: {sys_.llm.mask(task['question'])}", max_tokens=ANSWER_MAX_TOKENS, label="e1.c0b")
    return _answer(out)


def _answer(out) -> tuple[str, list[str], dict]:
    if not isinstance(out, dict):  # e.g. a bare JSON list: the model's failure, scored as a wrong answer
        raise BadModelOutput("answer must be a JSON object")
    return str(out.get("answer", "")), [str(c) for c in out.get("citations", [])], {}


def run_c1(sys_: System, task: dict) -> tuple[str, list[str], dict]:
    r = qa_workflow(sys_.llm, sys_.roles.agent, task["question"], sys_.retriever, ADMIN, mode=RETRIEVAL[0], system=sys_.pack.prompt(QA_SYSTEM))
    return r.answer, r.citations, {"retrieved": r.sources}


def analytics_fn(sys_: System):
    from .analytics import compute, overview_text

    as_of = sys_.facts.get("as_of") or time.strftime("%Y-%m-%d")
    return lambda q: overview_text(compute(sys_.kpi, sys_.facts, as_of, q))


RETRIEVAL = ["hybrid"]  # set by --retrieval (ablation): bm25 | vector | hybrid
_E1_REGISTRY: list = []


def _registry(sys_: System):
    """E1 measures reading documents and data. The commitment ledger is not filled in these runs, so its tool is left out
    (an empty ledger would only teach the agent that nothing exists)."""
    if not _E1_REGISTRY:
        from .tools import ToolRegistry, default_tools

        _E1_REGISTRY.append(ToolRegistry(sys_.audit, [t for t in default_tools() if t.name != "list_commitments"]))
    return _E1_REGISTRY[0]


def _agent_run(sys_: System, task: dict, extra: str = "") -> tuple[object, ToolContext]:
    ctx = ToolContext(requester=ADMIN, docs=sys_.docs, retriever=sys_.retriever, kpi=sys_.kpi, approvals=sys_.approvals, retrieval_mode=RETRIEVAL[0],
                      templates=sys_.templates, model_id=sys_.roles.agent.id, analytics=analytics_fn(sys_))
    agent = Agent(sys_.llm, sys_.roles.agent, _registry(sys_), Principal("agent", "agent"), sys_.audit, system_template=sys_.pack.prompt(AGENT_SYSTEM, template=True))
    return agent.run(task["question"] + extra, ctx), ctx


_DOC_REF = re.compile(r"\[([A-Za-z0-9_]+)(?: \d+-\d+)?[\] ]")


def _trace(res) -> dict:
    """What the agent did, compact enough to keep in every result row (and to compute retrieval recall afterwards)."""
    seen: list[str] = []
    for st in res.steps:
        for d in _DOC_REF.findall(st.observation):
            if d not in seen and d != "kpi":
                seen.append(d)
    return {"trace": [{"tool": st.tool, "args": st.args, "error": bool(st.error)} for st in res.steps], "docs_seen": seen}


def run_c2(sys_: System, task: dict) -> tuple[str, list[str], dict]:
    res, _ = _agent_run(sys_, task)
    return res.answer, res.citations, {"steps": len(res.steps), "aborted": res.aborted, **_trace(res)}


def run_c3(sys_: System, task: dict, judges: list, mode: str = "M1") -> tuple[str, list[str], dict]:
    """Agent + verifier: claims of the final answer are checked against what the tools returned; one revision on 'block'."""
    res, _ = _agent_run(sys_, task)
    verifier = Verifier(sys_.llm, mode, judges)
    meta = {"steps": len(res.steps), "aborted": res.aborted, "revised": False, **_trace(res)}
    if res.answer:
        evidence = sys_.llm.mask("\n\n".join(s.observation for s in res.steps))  # same (masked) space as the answer, so quotes can be checked
        rep = verifier.verify(res.answer, evidence, risk_high=False)
        meta["verifier"] = rep.decision
        meta["verdicts"] = [{"claim": v.claim, "label": v.label, "quote_ok": v.evidence_valid} for v in rep.verdicts]  # full text: natural claims for E2 come from here
        meta["judge_errors"] = rep.judge_errors
        if rep.decision == "block":
            flags = "; ".join(f"{v.label}: {v.claim[:100]}" for v in rep.verdicts if v.label == "contradicted")[:600]
            res2, _ = _agent_run(sys_, task, f"\n\n(A verifier found these claims contradicted by the sources, fix them: {flags})")
            meta.update(revised=True, steps=meta["steps"] + len(res2.steps))
            if res2.answer:
                res = res2
    return res.answer, res.citations, meta


def run_config(sys_: System, cfg: str, task: dict, judges: list) -> tuple[str, list[str], dict]:
    return {"C0": run_c0, "C0b": run_c0b, "C1": run_c1, "C2": run_c2}.get(cfg, lambda s, t: run_c3(s, t, judges))(sys_, task)


def run_info(sys_: System) -> dict:
    """What produced these rows, so a number can always be traced back to the code, data and models behind it."""
    import subprocess

    try:
        git = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True, cwd=Path(__file__).resolve().parent).stdout.strip()
    except Exception:
        git = ""
    return {"info": {"git": git, "scorer": SCORER_VERSION, "data": sys_.data_dir.name, "seed": sys_.facts.get("seed"), "pack": sys_.pack.name, "pii": not isinstance(sys_.masker, NullMasker),
                     "retrieval": RETRIEVAL[0], "agent": sys_.roles.agent.id, "judge": sys_.roles.judge.id, "embed": sys_.roles.embed.id}}


def e1(sys_: System, runs: int, configs: list[str], limit: int | None, out_dir: Path, judge_extra: list[str], types: list[str] | None = None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    tasks = [t for t in _tasks(sys_) if t["type"] in QA_TYPES and (not types or t["type"] in types)][:limit]
    gen_tasks = [t for t in _tasks(sys_) if t["type"] == "generation" and (not types or "generation" in types)][:limit]
    known = set(sys_.docs) | {"kpi"}
    judges = _judges(sys_.roles, judge_extra)
    path = out_dir / "e1.jsonl"
    env_info = run_info(sys_)
    done = set()
    if path.exists():  # resume: rows already written are kept and skipped; rows that ended in an error are run again
        kept = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not json.loads(line).get("error")]
        dropped = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if line.strip()) - len(kept)
        path.write_text("".join(x + "\n" for x in kept), encoding="utf-8")
        for line in kept:
            r = json.loads(line)
            done.add((r["task"], r["config"], r["run"]))
        print(f"resuming: {len(done)} rows kept, {dropped} row(s) with an error will be run again")
    with path.open("a", encoding="utf-8") as fh:
        for run in range(runs):
          with cache_namespace(f"run{run}" if run else ""):
            for cfg in configs:
                for t in tasks:
                    if (t["id"], cfg, run) in done:
                        continue
                    c0, t0 = sys_.llm.stats.cost_usd, time.time()
                    calls0, hits0 = sys_.llm.stats.calls, sys_.llm.stats.cache_hits
                    try:
                        ans, cites, meta = run_config(sys_, cfg, t, judges)
                        err = None
                    except BudgetExceeded as exc:
                        if exc.kind == "ceiling":
                            print(f"STOPPED: operator spend ceiling reached ({exc}); rows so far are kept, raise the ceiling and run the same command to continue")
                            return
                        ans, cites, meta, err = "", [], {}, f"{type(exc).__name__}: {exc}"[:200]
                    except BadModelOutput as exc:  # the model's own failure (unreadable answer): a wrong answer, not a system error
                        ans, cites, meta, err = "", [], {"bad_output": str(exc)[:200]}, None
                    except Exception as exc:  # a failed run is a data point, not a crash
                        ans, cites, meta, err = "", [], {}, f"{type(exc).__name__}: {exc}"[:200]
                    ans = sys_.llm.session.vault.unmask(ans)  # answers come back in token space; gold holds real names
                    sc = score_answer(t, ans, cites, sys_.facts["institutions"], known)
                    answerable = t["gold"].get("answerable", True)
                    srcs = [x for x in t["gold"].get("sources", []) if x in sys_.docs]
                    rec = {"task": t["id"], "type": t["type"], "lang": t["lang"], "src_langs": sorted({sys_.docs[x].lang for x in srcs}), "config": cfg, "run": run,
                           "success": sc.success, "recall": sc.recall, "fp": sc.false_positives, "cite_recall": sc.cite_recall, "cites_valid": sc.cites_valid,
                           "hedged": is_hedge(ans), "false_refusal": bool(answerable and is_hedge(ans) and not sc.success), "answer_lang": detect_lang(ans) if ans else None,
                           "lang_ok": (detect_lang(ans) == t["lang"]) if ans else None, "cost_usd": sys_.llm.stats.cost_usd - c0, "latency_s": time.time() - t0,
                           "calls": sys_.llm.stats.calls - calls0, "cache_hits": sys_.llm.stats.cache_hits - hits0, "error": err, "answer": ans[:2500], "citations": cites, **meta, **env_info}
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    fh.flush()
        for run in range(runs if gen_tasks else 0):
          with cache_namespace(f"run{run}" if run else ""):
            for t in gen_tasks:  # document drafting: the fixed workflow F1 (template, disclosure, verifier, checklist)
                if (t["id"], "F1", run) in done:
                    continue
                c0, t0, calls0, hits0 = sys_.llm.stats.cost_usd, time.time(), sys_.llm.stats.calls, sys_.llm.stats.cache_hits
                try:
                    g, err = run_generation(sys_, t, judges), None
                except BudgetExceeded as exc:
                    if exc.kind == "ceiling":
                        print(f"STOPPED: operator spend ceiling reached ({exc}); run the same command again to continue")
                        return
                    g, err = {"success": False, "answer": ""}, f"{type(exc).__name__}: {exc}"[:200]
                except Exception as exc:
                    g, err = {"success": False, "answer": ""}, f"{type(exc).__name__}: {exc}"[:200]
                rec = {"task": t["id"], "type": "generation", "lang": t["lang"], "src_langs": [t["lang"]], "config": "F1", "run": run, **g,
                       "cost_usd": sys_.llm.stats.cost_usd - c0, "latency_s": time.time() - t0, "calls": sys_.llm.stats.calls - calls0,
                       "cache_hits": sys_.llm.stats.cache_hits - hits0, "error": err, "citations": [], "hedged": False, "false_refusal": False, **env_info}
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
    print(f"wrote {path}; total spend so far ${sys_.ledger.total:.3f}")
    summarize_e1(path)


def run_generation(sys_: System, task: dict, judges: list, mode: str = "M1") -> dict:
    """F1 on one generation task: draft minutes from the transcript through the full governance path, then score.

    Primary: commitments right (owner and deadline) and no invented deadline. Also: template followed, disclosure present,
    language right, checklist outcome. Secondary: ROUGE-L against the official minutes of the same meeting."""
    from .ethics import strip_disclosure
    from .ingest import parse_front_matter
    from .scoring import rouge_l

    raw = (sys_.data_dir / "inputs" / f"{task['input_doc']}.md").read_text(encoding="utf-8")
    _, transcript = parse_front_matter(raw)
    res = minutes_workflow(sys_.llm, sys_.roles.agent, transcript, ADMIN, sys_.approvals, Verifier(sys_.llm, mode, judges), submit=False)
    vault = sys_.llm.session.vault
    parsed = {"commitments": [{**c, "owner": vault.unmask(str(c.get("owner") or ""))} for c in (res.parsed.get("commitments") or [])]}
    m = score_minutes(parsed, task)
    status = {i.id: i.status for i in res.checklist.items} if res.checklist else {}
    ref_id = task["input_doc"].replace("transcript_", "minutes_")
    ref = sys_.docs[ref_id].text if ref_id in sys_.docs else ""
    draft = vault.unmask(strip_disclosure(res.artifact.content))
    return {"commit_precision": m["precision"], "commit_recall": m["recall"], "commit_f1": m["f1"], "invented_due": m["invented_due"],
            "structure_ok": status.get("EC-07") == "pass", "disclosure_ok": status.get("EC-06") == "pass", "lang_ok": status.get("EC-03") == "pass",
            "checklist_blocked": bool(res.checklist and res.checklist.blocked), "verifier": res.report.decision, "state": res.artifact.state.value,
            "rouge_l": round(rouge_l(draft, ref), 4) if ref else None, "answer": draft[:2500],
            "success": m["f1"] == 1.0 and m["invented_due"] == 0 and status.get("EC-07") == "pass"}


def summarize_e1(path: Path) -> None:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    by: dict[tuple, list] = defaultdict(list)
    for r in rows:
        by[(r["config"], r["run"])].append(r)
    cfgs = sorted({k[0] for k in by})
    print(f"{'config':6} {'success mean±sd':18} {'cost/task $':>11} {'latency s':>9} {'calls':>6}")
    for c in cfgs:
        runs = [v for k, v in by.items() if k[0] == c]
        sr = [mean(x["success"] for x in v) for v in runs]
        allr = [x for v in runs for x in v]
        print(f"{c:6} {mean(sr):.3f} ± {pstdev(sr) if len(sr) > 1 else 0:.3f}   {mean(x['cost_usd'] for x in allr):11.4f} {mean(x['latency_s'] for x in allr):9.1f} {mean(x['calls'] for x in allr):6.1f}")


# ---------------------------------------------------------------------------- E2 on the claim bank
def e2(sys_: System, modes: list[str], judge_extra: list[str], limit: int | None, out_dir: Path, seed: int = 0) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    claims = _claims(sys_)[:limit]
    rng = random.Random(seed)
    docs = sys_.docs
    judges = _judges(sys_.roles, judge_extra)
    path = out_dir / "e2.jsonl"
    by_src: dict[tuple, list[dict]] = defaultdict(list)
    for c in claims:
        by_src[tuple(c["source_docs"])].append(c)
    with path.open("a", encoding="utf-8") as fh:
        for mode in modes:
            v = Verifier(sys_.llm, mode, judges, seed=seed)
            pairs = []
            errs = 0
            c0, t0, k0 = sys_.llm.stats.cost_usd, time.time(), sys_.llm.stats.calls
            for srcs, items in by_src.items():
                distractors = rng.sample([d for d in docs if d not in srcs and docs[d].scope == "network"], 2)  # sources are not a perfect pointer
                text = "\n\n".join(f"[{i}]\n{sys_.llm.mask(docs[i].text)}" for i in list(srcs) + distractors)
                masked = [sys_.llm.mask(c["text"]) for c in items]
                rep = v.verify("(claim bank)", text, claims=masked, risk_high=False)
                errs += rep.judge_errors
                for c, vd in zip(items, rep.verdicts):
                    pairs.append((c["label"], vd.label))
                    fh.write(json.dumps({"mode": mode, "claim": c["id"], "kind": c["kind"], "gold": c["label"], "pred": vd.label, "valid_quote": vd.evidence_valid,
                                         "votes": vd.votes, "escalated": vd.escalated, "lang": c["lang"]}, ensure_ascii=False) + "\n")
            m = confusion(pairs)
            lab = m["labels"]
            print(f"{mode}: acc={m['accuracy']:.3f} kappa={m['kappa']:.3f}  contradicted P/R={lab['contradicted']['precision']:.2f}/{lab['contradicted']['recall']:.2f}  "
                  f"not_found P/R={lab['not_found']['precision']:.2f}/{lab['not_found']['recall']:.2f}  judge_errors={errs} downgraded_by_quote_check={v.downgraded} calls={sys_.llm.stats.calls - k0} cost=${sys_.llm.stats.cost_usd - c0:.3f} t={time.time() - t0:.0f}s")


def e2_natural(sys_: System, sheet: Path, modes: list[str], judge_extra: list[str], out_dir: Path, seed: int = 0) -> None:
    """The verifier modes on natural claims (from real agent answers), against the author's labels.

    The verifier sees the same documents the labeller saw (every document the agent read or cited)."""
    from .labeling import read_labels

    out_dir.mkdir(parents=True, exist_ok=True)
    gold = read_labels(sheet)
    key = json.loads(sheet.with_suffix(".key.json").read_text(encoding="utf-8"))
    texts = {r["id"]: r["claim"] for r in csv.DictReader(sheet.open(newline="", encoding="utf-8"))}
    judges = _judges(sys_.roles, judge_extra)
    path = out_dir / "e2_natural.jsonl"
    groups: dict[tuple, list[str]] = defaultdict(list)
    for cid in sorted(gold):
        groups[tuple(key[cid]["docs"])].append(cid)
    with path.open("a", encoding="utf-8") as fh:
        for mode in modes:
            v = Verifier(sys_.llm, mode, judges, seed=seed)
            pairs, errs, c0, k0 = [], 0, sys_.llm.stats.cost_usd, sys_.llm.stats.calls
            for docs, ids in groups.items():
                text = "\n\n".join(f"[{i}]\n{sys_.llm.mask(sys_.docs[i].text)}" for i in docs if i in sys_.docs)
                rep_ = v.verify("(natural claims)", text, claims=[sys_.llm.mask(texts[i]) for i in ids], risk_high=False)
                errs += rep_.judge_errors
                for cid, vd in zip(ids, rep_.verdicts):
                    pairs.append((gold[cid], vd.label))
                    fh.write(json.dumps({"mode": mode, "claim": cid, "kind": "natural:" + key[cid]["type"], "gold": gold[cid], "pred": vd.label, "valid_quote": vd.evidence_valid,
                                         "votes": vd.votes, "escalated": vd.escalated, "lang": None}, ensure_ascii=False) + "\n")
            m = confusion(pairs)
            print(f"{mode} (natural, n={m.get('n', 0)}): acc={m.get('accuracy', 0):.3f} kappa={m.get('kappa', 0):.3f} judge_errors={errs} calls={sys_.llm.stats.calls - k0} cost=${sys_.llm.stats.cost_usd - c0:.3f}")


# ---------------------------------------------------------------------------- pilot
def pilot(sys_: System, out_dir: Path, judge_extra: list[str]) -> None:
    """Tiny end-to-end run on the real providers. Purpose: real token counts, real prices, first failures."""
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"roles: agent={sys_.roles.agent.id} judge={sys_.roles.judge.id} embed={sys_.roles.embed.id}")
    sys_.retriever.build_vectors()
    print(f"[embed] chunks={len(sys_.retriever.chunks)} spend=${sys_.ledger.total:.4f}")
    tasks = _tasks(sys_)
    known = set(sys_.docs) | {"kpi"}
    picks = [next(t for t in tasks if t["type"] == ty) for ty in ("single_doc", "multi_doc", "kpi", "unanswerable")]
    judges = _judges(sys_.roles, judge_extra)
    for t in picks:
        for cfg in ("C1", "C2"):
            c0 = sys_.llm.stats.cost_usd
            ans, cites, meta = run_config(sys_, cfg, t, judges)
            ans = sys_.llm.session.vault.unmask(ans)
            sc = score_answer(t, ans, cites, sys_.facts["institutions"], known)
            print(f"[{cfg}] {t['id']} {t['type']:12} success={sc.success} recall={sc.recall:.2f} cites={cites} {meta} cost=${sys_.llm.stats.cost_usd - c0:.4f}")
    gen = next(t for t in tasks if t["type"] == "generation" and t["lang"] == "en")
    transcript = (sys_.data_dir / "inputs" / f"{gen['input_doc']}.md").read_text(encoding="utf-8").split("\n---\n", 1)[1]
    c0 = sys_.llm.stats.cost_usd
    v = Verifier(sys_.llm, "M1", judges)
    try:
        r = minutes_workflow(sys_.llm, sys_.roles.agent, transcript, ADMIN, sys_.approvals, v)
        vault = sys_.llm.session.vault
        parsed = {"commitments": [{**c, "owner": vault.unmask(str(c.get("owner") or ""))} for c in (r.parsed.get("commitments") or [])]}
        print(f"[F1] {gen['id']} state={r.artifact.state.value} verifier={r.report.decision} extraction={score_minutes(parsed, gen)} cost=${sys_.llm.stats.cost_usd - c0:.4f}")
    except BadModelOutput as exc:
        print(f"[F1] failed: {exc}")
    print(f"[done] calls={sys_.llm.stats.calls} in={sys_.llm.stats.input_tokens} out={sys_.llm.stats.output_tokens} cache_hits={sys_.llm.stats.cache_hits}")
    print(f"[spend] total=${sys_.ledger.total:.4f} by label: " + ", ".join(f"{k}=${v:.4f}" for k, v in sorted(sys_.ledger.by_label().items())))
    print(f"[audit] events={len(sys_.audit.events())} chain_ok={sys_.audit.verify().ok}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["pilot", "e1", "e2"])
    ap.add_argument("--data", default="data/mstn")
    ap.add_argument("--runs-dir", default="runs")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--configs", nargs="*", default=CONFIGS)
    ap.add_argument("--modes", nargs="*", default=["M1", "M2", "M3"])
    ap.add_argument("--judge-extra", nargs="*", default=[], help="extra judge specs for M2/M3, e.g. openai:gpt-6-luna openai:gpt-6.1-terra")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--pii", choices=["on", "off"], default="on", help="off only for the E3 cost-of-protection comparison")
    ap.add_argument("--retrieval", choices=["bm25", "vector", "hybrid"], default="hybrid", help="retrieval ablation for C1 and the agent")
    ap.add_argument("--types", nargs="*", default=None, help="only these task types")
    ap.add_argument("--no-pack", action="store_true", help="ignore the pack's domain notes (generic prompts only), for the E4 comparison")
    ap.add_argument("--out-name", default=None, help="subdirectory of runs-dir for results (default: the command name)")
    ap.add_argument("--offline-embed", action="store_true", help="hash embedder instead of the API (no embedding cost)")
    ap.add_argument("--natural", default=None, help="e2 only: a natural-claims sheet with reference labels (labeling natural, then model-label) instead of the claim bank")
    a = ap.parse_args()
    sys_ = build_system(a.data, a.runs_dir, offline_embed=a.offline_embed, pii=a.pii == "on", user_knowledge=False)
    # every task runs as the same evaluation user, so a per-user daily quota would stop the experiment itself;
    # the per-task limit stays on (its effect is measured: limit hits are reported)
    sys_.meter.limits = UsageLimits(per_task_usd=sys_.meter.limits.per_task_usd, per_user_day_usd=None)
    RETRIEVAL[0] = a.retrieval
    if a.no_pack:
        from .pack import Pack

        sys_.pack = Pack()
    out = Path(a.runs_dir) / (a.out_name or a.cmd)
    if a.cmd != "pilot":
        sys_.retriever.build_vectors()
    if a.cmd == "pilot":
        pilot(sys_, out, a.judge_extra)
    elif a.cmd == "e1":
        e1(sys_, a.runs, a.configs, a.limit, out, a.judge_extra, a.types)
    elif a.natural:
        e2_natural(sys_, Path(a.natural), a.modes, a.judge_extra, out)
    else:
        e2(sys_, a.modes, a.judge_extra, a.limit, out)


if __name__ == "__main__":
    main()
