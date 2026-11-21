"""Read experiment rows and report what they support, with uncertainty.

    python -m ednet.analysis e1 runs/e1/e1.jsonl [more.jsonl ...] --data data/mstn_s8
    python -m ednet.analysis e1 runs/e1/e1.jsonl --compare C2 C3
    python -m ednet.analysis e2 runs/e2/e2.jsonl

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

from .scoring import confusion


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


def report_e1(rows: list[dict], data: str | None, compare: list[str] | None) -> str:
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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["e1", "e2"])
    ap.add_argument("files", nargs="+")
    ap.add_argument("--data", default=None, help="data directory, to compute retrieval recall against the gold sources")
    ap.add_argument("--compare", nargs=2, default=None)
    a = ap.parse_args()
    if a.cmd == "e1":
        print(report_e1(load(a.files), a.data, a.compare))
    else:
        rows = [json.loads(line) for f in a.files for line in Path(f).read_text(encoding="utf-8").splitlines() if line.strip()]
        print(report_e2(rows))


if __name__ == "__main__":
    main()
