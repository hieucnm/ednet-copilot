"""Read experiment rows and report what they support, with uncertainty.

    python -m ednet.analysis e1 runs/e1/e1.jsonl [more.jsonl ...] --data data/mstn_s8
    python -m ednet.analysis e1 runs/e1/e1.jsonl --compare C2 C3
    python -m ednet.analysis e2 runs/e2/e2.jsonl
    python -m ednet.analysis rescore runs/e1/e1.jsonl   # re-apply the current refusal detector to recorded answers

Success rates carry 95% bootstrap intervals that resample *tasks* (runs of the same task are averaged first), so a
difference of one task out of a few dozen shows up as the noise it is. Latency uses only rows that made no cached call.
"""

from __future__ import annotations

import argparse
import json
import random
from collections import defaultdict
from pathlib import Path
from statistics import mean as _mean

from .scoring import SCORER_VERSION, confusion, is_hedge


def mean(xs) -> float:
    xs = list(xs)
    return _mean(xs) if xs else float("nan")


def load(paths: list[str]) -> list[dict]:
    rows: dict[tuple, dict] = {}
    for p in paths:
        for line in Path(p).read_text(encoding="utf-8").splitlines():
            if line.strip():
                r = json.loads(line)
                rows[(r["task"], r["config"], r["run"])] = r  # a later row for the same cell replaces an earlier one
    return list(rows.values())


def per_task(rows: list[dict], key: str = "success") -> dict[str, float]:
    by: dict[str, list[float]] = defaultdict(list)
    for r in rows:
        by[r["task"]].append(float(r[key]))
    return {t: mean(v) for t, v in by.items()}


def boot_ci(values: list[float], n: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    """(mean, low, high) of the mean over tasks, 95% percentile bootstrap."""
    if not values:
        return (float("nan"),) * 3
    rng = random.Random(seed)
    k = len(values)
    ms = sorted(mean(rng.choices(values, k=k)) for _ in range(n))
    return mean(values), ms[int(0.025 * n)], ms[int(0.975 * n) - 1]


def fmt(ci: tuple[float, float, float]) -> str:
    return f"{ci[0]:.2f} [{ci[1]:.2f}-{ci[2]:.2f}]"


def paired_diff(a: list[dict], b: list[dict], n: int = 2000, seed: int = 0) -> tuple[float, float, float]:
    pa, pb = per_task(a), per_task(b)
    tasks = sorted(set(pa) & set(pb))
    return boot_ci([pa[t] - pb[t] for t in tasks], n, seed)


def retrieval_recall(rows: list[dict], gold: dict[str, list[str]]) -> float | None:
    """Share of the gold source documents the configuration actually looked at (C1: retrieved, agent: docs_seen)."""
    vals = []
    for r in rows:
        want = [s for s in gold.get(r["task"], []) if s != "kpi"]
        seen = set(r.get("retrieved") or r.get("docs_seen") or [])
        if want and (r.get("retrieved") is not None or r.get("docs_seen") is not None):
            vals.append(sum(s in seen for s in want) / len(want))
    return mean(vals) if vals else None


def c3_totals(rows: list[dict]) -> list[dict]:
    """C3 replays the agent trajectory recorded by C2 in the same run (same requests) and adds the verifier, so its own
    row only carries the verifier's cost and a replayed (near-zero) agent latency. The true cost and latency of C3 are
    C2's agent cost and latency plus C3's own. Rows without a paired C2 row are left as they are."""
    c2 = {(r["task"], r["run"]): r for r in rows if r.get("config") == "C2"}
    out = []
    for r in rows:
        p = c2.get((r["task"], r["run"])) if r.get("config") == "C3" and r.get("cache_hits") else None
        if p is not None:
            r = {**r, "cost_usd": r["cost_usd"] + p["cost_usd"], "latency_s": r["latency_s"] + p["latency_s"], "cache_hits": 0, "c3_paired": True}
        out.append(r)
    return out


def report_e1(rows: list[dict], data: str | None, compare: list[str] | None) -> str:
    rows = c3_totals(rows)
    cfgs = [c for c in ["C0", "C0b", "C1", "C2", "C3"] if any(r["config"] == c for r in rows)]
    cfgs += sorted({r["config"] for r in rows} - set(cfgs))
    types = sorted({r["type"] for r in rows})
    gold = {}
    if data:
        gold = {t["id"]: t["gold"].get("sources", []) for t in json.loads((Path(data) / "tasks.json").read_text(encoding="utf-8"))}
    out = []
    n_runs = len({r["run"] for r in rows})
    out.append(f"{len(rows)} rows, {len({r['task'] for r in rows})} tasks, {n_runs} run(s); success = mean over tasks [95% bootstrap interval]")
    out.append(f"\n{'config':6}{'all':>18}" + "".join(f"{t[:12]:>25}" for t in types))
    for c in cfgs:
        rc = [r for r in rows if r["config"] == c]
        line = f"{c:6}{fmt(boot_ci(list(per_task(rc).values()))):>18}"
        for t in types:
            rt = [r for r in rc if r["type"] == t]
            line += (fmt(boot_ci(list(per_task(rt).values()))) + f" n={len({r['task'] for r in rt})}").rjust(25) if rt else "-".rjust(25)
        out.append(line)
    out.append(f"\n{'config':6}{'false refusal':>15}{'right language':>16}{'cost/task $':>13}{'latency s':>11}{'calls':>7}{'cache hit':>11}{'retr. recall':>14}")
    for c in cfgs:
        rc = [r for r in rows if r["config"] == c]
        ans = [r for r in rc if r["type"] != "unanswerable"]
        cold = [r for r in rc if r.get("cache_hits", 0) == 0]
        rr = retrieval_recall(rc, gold)
        out.append(f"{c:6}{mean(r.get('false_refusal', False) for r in ans):15.2f}{mean(bool(r.get('lang_ok')) for r in rc if r.get('lang_ok') is not None):16.2f}"
                   f"{mean(r['cost_usd'] for r in rc):13.4f}{(mean(r['latency_s'] for r in cold) if cold else float('nan')):11.1f}{mean(r['calls'] for r in rc):7.1f}"
                   f"{sum(r.get('cache_hits', 0) > 0 for r in rc) / len(rc):11.2f}{('%.2f' % rr) if rr is not None else '-':>14}")
    out.append("\nby language of the question and of the gold source documents (all configs separately)")
    pairs = sorted({(r["lang"], "+".join(r.get("src_langs") or ["?"])) for r in rows})
    out.append(f"{'config':6}" + "".join(f"{q + '->' + d:>14}" for q, d in pairs))
    for c in cfgs:
        rc = [r for r in rows if r["config"] == c]
        out.append(f"{c:6}" + "".join(f"{mean(r['success'] for r in rc if (r['lang'], '+'.join(r.get('src_langs') or ['?'])) == p):14.2f}" if any((r['lang'], '+'.join(r.get('src_langs') or ['?'])) == p for r in rc) else f"{'-':>14}" for p in pairs))
    errs = sum(1 for r in rows if r.get("error"))
    ab = defaultdict(int)
    for r in rows:
        if r.get("aborted"):
            ab[(r["config"], r["aborted"])] += 1
    out.append(f"\nerrors: {errs}; agent stopped early: " + (", ".join(f"{c}/{a}={n}" for (c, a), n in sorted(ab.items())) or "none"))
    if compare:
        a, b = ([r for r in rows if r["config"] == c] for c in compare)
        out.append(f"\nPaired difference {compare[0]} - {compare[1]} (success, over tasks): {fmt(paired_diff(a, b))}")
    return "\n".join(out)


def report_e2(rows: list[dict]) -> str:
    last = {(r["mode"], r["claim"]): r for r in rows}
    out = []
    for mode in dict.fromkeys(r["mode"] for r in rows):
        rs = [r for (m, _), r in last.items() if m == mode]
        res = confusion([(r["gold"], r["pred"]) for r in rs])
        by_kind: dict[str, list[bool]] = defaultdict(list)
        for r in rs:
            by_kind[r["kind"]].append(r["gold"] == r["pred"])
        out.append(f"{mode}: n={res['n']} accuracy={res['accuracy']:.3f} kappa={res['kappa']:.3f}  " + "  ".join(f"{k}={sum(v)}/{len(v)}" for k, v in sorted(by_kind.items())))
    return "\n".join(out)


def _pct(xs: list[float], q: float) -> float:
    xs = sorted(xs)
    return xs[min(len(xs) - 1, max(0, int(round(q * (len(xs) - 1)))))] if xs else float("nan")


def report_limits(rows: list[dict], task_limit: float = 0.10, step_limit: int = 12) -> str:
    """Resource limits measured on the agent configurations: how many steps and how much a task really needs,
    how often a run stops at a limit (the false-block rate if the request was legitimate) and what it costs in accuracy."""
    out = []
    for c in ("C2", "C3"):
        rc = [r for r in rows if r.get("config") == c and "steps" in r]
        if not rc:
            continue
        steps = [r["steps"] for r in rc]
        cost = [r["cost_usd"] for r in rc if not r.get("cache_hits")]
        stops: dict[str, int] = defaultdict(int)
        for r in rc:
            if r.get("aborted"):
                stops[r["aborted"]] += 1
        hit = [r for r in rc if r.get("aborted") in {"max_steps", "max_seconds", "budget"}]
        ok = [r for r in rc if not r.get("aborted")]
        out.append(f"{c}: n={len(rc)} steps p50={_pct(steps, .5)} p95={_pct(steps, .95)} max={max(steps)} (limit {step_limit})"
                   + (f"; cost/task p50=${_pct(cost, .5):.4f} p95=${_pct(cost, .95):.4f} max=${max(cost):.4f} (limit ${task_limit:.2f}, max is {max(cost) / task_limit:.0%} of it)" if cost else ""))
        out.append(f"    stopped at a resource limit: {len(hit)}/{len(rc)} = {len(hit) / len(rc):.1%}; success when stopped {mean(r['success'] for r in hit) if hit else float('nan'):.2f} vs {mean(r['success'] for r in ok) if ok else float('nan'):.2f} otherwise; "
                   + "all stops: " + (", ".join(f"{k}={v}" for k, v in sorted(stops.items())) or "none"))
        by_t = defaultdict(list)
        for r in rc:
            by_t[r["type"]].append(r)
        out.append("    limit hits by task type: " + ", ".join(f"{t}={sum(r.get('aborted') in {'max_steps', 'max_seconds', 'budget'} for r in v)}/{len(v)}" for t, v in sorted(by_t.items())))
    return "\n".join(out) or "no agent rows"


def rescore_rows(rows: list[dict]) -> tuple[list[dict], int]:
    """Re-apply the current refusal detector to recorded answers (no model call). Only refusal-dependent fields change:
    success of unanswerable tasks (success = the answer declines), ``hedged`` and ``false_refusal``. Answerable tasks are
    scored on gold keys, which the detector does not touch. Returns the rows and how many of them changed."""
    changed = 0
    for r in rows:
        if r.get("type") == "generation" or "hedged" not in r:
            continue
        before = (r["success"], r["hedged"], r["false_refusal"])
        hedged = is_hedge(r.get("answer") or "")
        r["hedged"] = hedged
        if r["type"] == "unanswerable":
            r["success"] = hedged
            r["recall"] = 1.0 if hedged else 0.0
            r["false_refusal"] = False
        else:
            r["false_refusal"] = bool(hedged and not r["success"])
        if "info" in r:
            r["info"]["scorer"] = SCORER_VERSION
        changed += before != (r["success"], r["hedged"], r["false_refusal"])
    return rows, changed


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["e1", "e2", "limits", "rescore"])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--data", default=None, help="data directory, to compute retrieval recall against the gold sources")
    ap.add_argument("--compare", nargs=2, default=None)
    a = ap.parse_args()
    if a.cmd == "e1":
        print(report_e1(load(a.files), a.data, a.compare))
    elif a.cmd == "rescore":
        for f in a.files:
            raw = [json.loads(line) for line in Path(f).read_text(encoding="utf-8").splitlines() if line.strip()]  # every line kept, in order
            rows, changed = rescore_rows(raw)
            Path(f).write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
            print(f"{f}: {changed} rows changed, scorer {SCORER_VERSION}")
    elif a.cmd == "limits":
        print(report_limits(load(a.files)))
    else:
        rows = [json.loads(line) for f in a.files for line in Path(f).read_text(encoding="utf-8").splitlines() if line.strip()]
        print(report_e2(rows))


if __name__ == "__main__":
    main()
