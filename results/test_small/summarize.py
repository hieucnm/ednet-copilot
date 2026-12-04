"""Numbers for the thesis tables from the test-set runs (reads rows only; no API)."""
import json
import sys
from collections import defaultdict
from pathlib import Path
from statistics import mean

sys.path.insert(0, "src")
from ednet.analysis import boot_ci, c3_totals, load, paired_diff, per_task, report_e2, report_limits  # noqa: E402

TYPES = ["single_doc", "multi_doc", "kpi", "multi_step", "knowledge", "unanswerable"]


def fmt(ci):
    m, lo, hi = ci
    return f"{m:.2f} [{lo:.2f}-{hi:.2f}]"


def e1_table(path, data):
    rows = c3_totals([r for r in load([path]) if r["type"] != "generation"])
    print(f"\n### {path}  ({len(rows)} rows, {len({r['task'] for r in rows})} tasks)")
    print("cfg  all | " + " | ".join(TYPES) + " | false_refusal | cost/task | latency(cold) | calls")
    for c in ["C0", "C0b", "C1", "C2", "C3"]:
        rc = [r for r in rows if r["config"] == c]
        if not rc:
            continue
        cells = [fmt(boot_ci(list(per_task(rc).values())))]
        for t in TYPES:
            rt = [r for r in rc if r["type"] == t]
            cells.append(fmt(boot_ci(list(per_task(rt).values()))) if rt else "-")
        ans = [r for r in rc if r["type"] != "unanswerable"]
        cold = [r for r in rc if not r.get("cache_hits")]
        cells += [f"{mean(r.get('false_refusal', False) for r in ans):.2f}", f"{mean(r['cost_usd'] for r in rc):.4f}",
                  f"{mean(r['latency_s'] for r in cold):.1f}" if cold else "-", f"{mean(r['calls'] for r in rc):.1f}"]
        print(c, " | ".join(cells))
    for a, b in [("C3", "C2"), ("C2", "C1"), ("C0b", "C2"), ("C0b", "C3")]:
        ra = [r for r in rows if r["config"] == a]
        rb = [r for r in rows if r["config"] == b]
        if ra and rb:
            print(f"paired {a}-{b}: {fmt(paired_diff(ra, rb))}")
    # knowledge split
    tasks = {t["id"]: t for t in json.loads((Path(data) / "tasks.json").read_text(encoding="utf-8"))}
    for c in ["C0", "C0b", "C1", "C2", "C3"]:
        rk = [r for r in rows if r["config"] == c and r["type"] == "knowledge"]
        if rk:
            kb = [r for r in rk if tasks[r["task"]]["gold"].get("kb_only")]
            ap = [r for r in rk if not tasks[r["task"]]["gold"].get("kb_only")]
            print(f"knowledge {c}: kb_only {mean(r['success'] for r in kb):.2f} (n={len({r['task'] for r in kb})})  applied {mean(r['success'] for r in ap):.2f} (n={len({r['task'] for r in ap})})")
    # language pairs
    print("language (question->source):")
    for c in ["C0b", "C1", "C2", "C3"]:
        by = defaultdict(list)
        for r in rows:
            if r["config"] == c and r["type"] not in {"unanswerable", "kpi"}:
                by[(r["lang"], "+".join(r.get("src_langs") or ["?"]))].append(r["success"])
        print(" ", c, {f"{q}->{d}": f"{mean(v):.2f} (n={len(v)})" for (q, d), v in sorted(by.items())})
        ok = [r for r in rows if r["config"] == c and r.get("lang_ok") is not None]
        if ok:
            print("    right language:", f"{mean(r['lang_ok'] for r in ok):.2f}")
    print(report_limits(load([path])))
    total = sum(r["cost_usd"] for r in load([path]))
    print(f"total cost of this file: ${total:.3f}")


def f1(path):
    rows = [r for r in load([path]) if r["type"] == "generation"]
    if not rows:
        return
    print(f"\n### F1 minutes ({len(rows)} rows)")
    for k in ["commit_precision", "commit_recall", "commit_f1", "invented_due", "rouge_l"]:
        v = [r[k] for r in rows if r.get(k) is not None]
        print(f"  {k}: mean {mean(v):.3f}")
    for k in ["structure_ok", "disclosure_ok", "lang_ok", "checklist_blocked", "success"]:
        print(f"  {k}: {sum(bool(r.get(k)) for r in rows)}/{len(rows)}")
    for lang in ("en", "vi"):
        rl = [r for r in rows if r["lang"] == lang]
        if rl:
            print(f"  {lang}: f1 {mean(r['commit_f1'] for r in rl):.3f}, invented {sum(r['invented_due'] for r in rl)}, n={len(rl)}")
    print("  verifier:", {d: sum(r.get('verifier') == d for r in rows) for d in ("pass", "flag", "block")}, "states:", {s: sum(r.get('state') == s for r in rows) for s in {r.get('state') for r in rows}})


if __name__ == "__main__":
    e1_table("runs/test_s8/e1/e1.jsonl", "data/mstn_s8")
    f1("runs/test_s8/e1/e1.jsonl")
    if Path("runs/test_s8_large/e1/e1.jsonl").exists():
        e1_table("runs/test_s8_large/e1/e1.jsonl", "data/mstn_s8_large")
    for name in ("e1_bm25", "e1_vector", "e1_nopii"):
        p = Path(f"runs/test_s8/{name}/e1.jsonl")
        if p.exists():
            rows = load([p])
            print(f"\n### {name}")
            for c in ("C1", "C2"):
                rc = [r for r in rows if r["config"] == c]
                if rc:
                    print(c, fmt(boot_ci(list(per_task(rc).values()))))
    p = Path("runs/test_s8/e2/e2.jsonl")
    if p.exists():
        print("\n### E2 claim bank\n" + report_e2([json.loads(x) for x in p.read_text().splitlines() if x.strip()]))
