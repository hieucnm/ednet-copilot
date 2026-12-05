"""Human (or strong-LLM) labelling sheets for claims, and agreement statistics.

The verifier is measured against labels that do not come from itself. Two sources:
* the synthetic claim bank, whose labels are true by construction, and
* "natural" claims taken from real model answers, which need an independent labeller.

``export`` writes a blind sheet (claim text and the source passages, never the gold label, the claim kind or any
verifier output). A labeller fills ``label`` with supported / contradicted / not_found and may quote the evidence.
``agreement`` compares two label sets (labeller vs labeller, labeller vs gold, labeller vs verifier) with accuracy
and Cohen's kappa. The labeller can be the author or an LLM; the report says which (human-LLM agreement).
"""

from __future__ import annotations

import argparse
import csv
import json
import random
from pathlib import Path

from .scoring import confusion

LABELS = ("supported", "contradicted", "not_found")
GUIDE = """Label each claim using ONLY the source text in the same row.
supported     the source states it, including every name, number and date in the claim
contradicted  the source states something that conflicts with it (other owner, date, number or status)
not_found     the source neither supports nor contradicts it
A claim that is partly right and partly wrong is contradicted. Do not use outside knowledge."""


def export_sheet(items: list[dict], out_csv: str | Path, seed: int = 1) -> list[str]:
    """items: [{"id", "text", "sources": str}]. Rows are shuffled so the order carries no information."""
    rows = list(items)
    random.Random(seed).shuffle(rows)
    out = Path(out_csv)
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "claim", "source_text", "label", "evidence_quote", "note"])
        for r in rows:
            w.writerow([r["id"], r["text"], r["sources"], "", "", ""])
    out.with_suffix(".guide.txt").write_text(GUIDE + "\n", encoding="utf-8")
    return [r["id"] for r in rows]


def read_labels(path: str | Path) -> dict[str, str]:
    """id -> label. Blank rows are skipped; an unknown label is an error, not a guess."""
    out: dict[str, str] = {}
    with Path(path).open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            lab = (row.get("label") or "").strip().lower().replace(" ", "_")
            if not lab:
                continue
            if lab not in LABELS:
                raise ValueError(f"row {row.get('id')}: unknown label {lab!r} (use {', '.join(LABELS)})")
            out[row["id"]] = lab
    return out


def agreement(a: dict[str, str], b: dict[str, str]) -> dict:
    ids = sorted(set(a) & set(b))
    res = confusion([(a[i], b[i]) for i in ids])
    res["n_compared"] = len(ids)
    res["disagreements"] = [i for i in ids if a[i] != b[i]]
    return res


def bank_sheet(data_dir: str | Path, n: int, seed: int = 1) -> tuple[list[dict], dict[str, str]]:
    """A label-stratified sample of the synthetic claim bank, blind, plus its gold (kept apart from the sheet)."""
    d = Path(data_dir)
    claims = json.loads((d / "claims.json").read_text(encoding="utf-8"))
    rng = random.Random(seed)
    by: dict[str, list[dict]] = {}
    for c in claims:
        by.setdefault(c["label"], []).append(c)
    pick: list[dict] = []
    for lab, items in sorted(by.items()):
        pick += rng.sample(items, min(len(items), n // len(by)))
    items = []
    for c in pick:
        text = "\n\n".join(f"[{i}]\n" + (d / "corpus" / f"{i}.md").read_text(encoding="utf-8") for i in c["source_docs"] if (d / "corpus" / f"{i}.md").exists())
        items.append({"id": c["id"], "text": c["text"], "sources": text})
    return items, {c["id"]: c["label"] for c in pick}


# ---------------------------------------------------------------------------- natural claims (E2) and answer spot-check (E1)
def _system(data_dir: str | Path, runs_dir: str | Path):
    """The wired system for unmasking and for the model labeller (offline embeddings; real providers only if called)."""
    from .wiring import build_system

    return build_system(data_dir, runs_dir, offline_embed=True, user_knowledge=False)


def _doc_text(sys_, ids: list[str]) -> str:
    return "\n\n".join(f"[{i}]\n{sys_.docs[i].text}" for i in ids if i in sys_.docs)


def natural_sheet(e1_rows: list[dict], sys_, n: int, seed: int = 1) -> tuple[list[dict], dict]:
    """Claims the verifier extracted from real agent answers (C3, first run), with the documents the answer cites.

    Sampled round-robin over task types, so no type dominates. The sheet is blind: no verifier label, no gold."""
    vault = sys_.llm.session.vault
    by_type: dict[str, list[dict]] = {}
    seen: set[str] = set()
    for r in e1_rows:
        if r.get("config") != "C3" or r.get("run") != 0:
            continue
        # the documents the answer cites (what a reader would check); if it cites none, the first documents the agent read
        docs = list(dict.fromkeys(c for c in (r.get("citations") or []) if c in sys_.docs))[:4] or [d for d in (r.get("docs_seen") or []) if d in sys_.docs][:3]
        for v in r.get("verdicts") or []:
            text = vault.unmask(v["claim"])
            if not docs or text in seen:
                continue
            seen.add(text)
            by_type.setdefault(r["type"], []).append({"task": r["task"], "type": r["type"], "text": text, "docs": docs, "verifier": v["label"]})
    rng = random.Random(seed)
    for v in by_type.values():
        rng.shuffle(v)
    pick: list[dict] = []
    while len(pick) < n and any(by_type.values()):
        for t in sorted(by_type):
            if by_type[t] and len(pick) < n:
                pick.append(by_type[t].pop())
    items, key = [], {}
    for i, c in enumerate(pick, start=1):
        cid = f"N{i:03d}"
        items.append({"id": cid, "text": c["text"], "sources": _doc_text(sys_, c["docs"])})
        key[cid] = {k: c[k] for k in ("task", "type", "docs", "verifier")}
    return items, key


MODEL_LABEL_SYSTEM = GUIDE + """
Answer with one JSON object only: {"label": "supported" | "contradicted" | "not_found", "evidence_quote": "<exact words from the source, or empty>"}"""


def model_label(sheet: str | Path, out: str | Path, sys_, model: str) -> int:
    """A stronger model that is not one of the judges labels the sheet blind (same guide as the author). Calls go through the gateway."""
    from .models import parse_spec

    spec = parse_spec(model)
    rows = list(csv.DictReader(Path(sheet).open(newline="", encoding="utf-8")))
    fields = ["id", "claim", "source_text", "label", "evidence_quote", "note"]
    kept = [r for r in csv.DictReader(Path(out).open(newline="", encoding="utf-8")) if (r.get("label") or "").strip()] if Path(out).exists() else []
    done = {r["id"] for r in kept}  # resume: labelled rows are kept, blank (failed) rows are tried again
    with Path(out).open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(fields)
        for r in kept:
            w.writerow([r.get(k, "") for k in fields])
        for r in rows:
            if r["id"] in done:
                continue
            user = f"SOURCE:\n{r['source_text']}\n\nCLAIM:\n{r['claim']}"
            try:
                data = sys_.llm.complete_json(spec, MODEL_LABEL_SYSTEM, user, max_tokens=600, label="label.model")
                lab = str(data.get("label", "")).strip().lower()
                note = f"labelled by {model}" if lab in LABELS else f"unreadable reply from {model}"
                lab = lab if lab in LABELS else ""
                w.writerow([r["id"], r["claim"], "", lab, str(data.get("evidence_quote", ""))[:300], note])
            except Exception as exc:  # an unreadable reply stays blank and is reported, never guessed
                w.writerow([r["id"], r["claim"], "", "", "", f"error: {type(exc).__name__}"])
            fh.flush()
    return len(rows)


def answers_sheet(e1_rows: list[dict], tasks: list[dict], n: int, seed: int = 1) -> tuple[list[dict], dict]:
    """A sample of scored E1 answers for a person to judge right or wrong, to measure the automatic scorer.

    Stratified by task type and over the configurations that read documents (C1, C2, C3), first run only."""
    tmap = {t["id"]: t for t in tasks}
    rng = random.Random(seed)
    pool: dict[str, list[dict]] = {}
    for r in e1_rows:
        if r.get("run") == 0 and r.get("config") in {"C1", "C2", "C3"} and r.get("type") != "generation" and r["task"] in tmap:
            pool.setdefault(r["type"], []).append(r)
    for v in pool.values():
        rng.shuffle(v)
    pick: list[dict] = []
    while len(pick) < n and any(pool.values()):
        for t in sorted(pool):
            if pool[t] and len(pick) < n:
                pick.append(pool[t].pop())
    items, key = [], {}
    for i, r in enumerate(pick, start=1):
        g = tmap[r["task"]]["gold"]
        want = "; ".join(f"{k}: {', '.join(map(str, v))}" for k, v in g.items() if k in {"people", "dates", "numbers", "orgs"} and v) or "should say the information is not in the documents"
        aid = f"A{i:03d}"
        items.append({"id": aid, "question": tmap[r["task"]]["question"], "expected": want, "answer": r.get("answer", "")})
        key[aid] = {"task": r["task"], "type": r["type"], "config": r["config"], "auto": "correct" if r["success"] else "wrong"}
    return items, key


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("export", help="write a blind sheet from the claim bank")
    e.add_argument("--data", default="data/mstn")
    e.add_argument("--n", type=int, default=60)
    e.add_argument("--out", default="runs/labeling/bank_sheet.csv")
    e.add_argument("--seed", type=int, default=1)
    g = sub.add_parser("agree", help="agreement between a filled sheet and gold, or between two filled sheets")
    g.add_argument("sheet")
    g.add_argument("--other", help="a second filled sheet; default is the gold of the claim bank")
    g.add_argument("--data", default="data/mstn")
    nx = sub.add_parser("natural", help="blind sheet of natural claims from E1 (C3) answers, to be labelled blind (e.g. by model-label)")
    nx.add_argument("--e1", required=True)
    nx.add_argument("--data", required=True)
    nx.add_argument("--n", type=int, default=100)
    nx.add_argument("--out", default="runs/labeling/natural_sheet.csv")
    ml = sub.add_parser("model-label", help="a stronger model that is not one of the judges labels a sheet blind (API cost)")
    ml.add_argument("sheet")
    ml.add_argument("--data", required=True)
    ml.add_argument("--model", default="anthropic:claude-sonnet-5-5")
    ml.add_argument("--out", required=True)
    ml.add_argument("--n", type=int, default=None, help="label only the first n rows of the sheet")
    ax = sub.add_parser("answers", help="sheet of E1 answers for a person to mark correct/wrong (scorer check)")
    ax.add_argument("--e1", required=True)
    ax.add_argument("--data", required=True)
    ax.add_argument("--n", type=int, default=40)
    ax.add_argument("--out", default="runs/labeling/answers_sheet.csv")
    aa = sub.add_parser("answers-agree", help="agreement between the person's marks and the automatic scorer")
    aa.add_argument("sheet")
    a = ap.parse_args()
    if a.cmd == "natural":
        import tempfile

        rows = [json.loads(x) for x in Path(a.e1).read_text(encoding="utf-8").splitlines() if x.strip()]
        with tempfile.TemporaryDirectory() as tmp:
            items, key = natural_sheet(rows, _system(a.data, tmp), a.n)
        export_sheet(items, a.out)
        Path(a.out).with_suffix(".key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"wrote {a.out} ({len(items)} claims, blind) and its key (task, documents, verifier label); do not open the key before labelling")
        return
    if a.cmd == "model-label":
        rows = list(csv.DictReader(Path(a.sheet).open(newline="", encoding="utf-8")))
        sheet = a.sheet
        if a.n:
            sheet = str(Path(a.out).with_suffix(".input.csv"))
            with Path(sheet).open("w", newline="", encoding="utf-8") as fh:
                w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
                w.writeheader()
                w.writerows(rows[: a.n])
        s = _system(a.data, Path(a.out).parent / "_model_label_runs")
        print(f"labelled {model_label(sheet, a.out, s, a.model)} rows with {a.model}; spend ${s.ledger.total:.4f} (this process)")
        return
    if a.cmd == "answers":
        rows = [json.loads(x) for x in Path(a.e1).read_text(encoding="utf-8").splitlines() if x.strip()]
        items, key = answers_sheet(rows, json.loads((Path(a.data) / "tasks.json").read_text(encoding="utf-8")), a.n)
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["id", "question", "expected", "answer", "verdict", "note"])
            for it in items:
                w.writerow([it["id"], it["question"], it["expected"], it["answer"], "", ""])
        out.with_suffix(".key.json").write_text(json.dumps(key, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"wrote {out} ({len(items)} answers); fill verdict with correct or wrong, then run answers-agree")
        return
    if a.cmd == "answers-agree":
        key = json.loads(Path(a.sheet).with_suffix(".key.json").read_text(encoding="utf-8"))
        marks = {r["id"]: r["verdict"].strip().lower() for r in csv.DictReader(Path(a.sheet).open(newline="", encoding="utf-8")) if r.get("verdict", "").strip()}
        bad = {i: v for i, v in marks.items() if v not in {"correct", "wrong"}}
        if bad:
            raise SystemExit(f"use correct or wrong: {bad}")
        pairs = [(marks[i], key[i]["auto"]) for i in sorted(marks)]
        res = confusion(pairs, labels=("correct", "wrong"))
        print(f"n={res['n']} agreement={res['accuracy']:.3f} kappa={res['kappa']:.3f} disagreements={[i for i in sorted(marks) if marks[i] != key[i]['auto']]}")
        return
    if a.cmd == "export":
        items, gold = bank_sheet(a.data, a.n, a.seed)
        export_sheet(items, a.out, a.seed)
        Path(a.out).with_suffix(".gold.json").write_text(json.dumps(gold), encoding="utf-8")
        print(f"wrote {a.out} ({len(items)} claims) and the gold next to it; do not show the gold to the labeller")
    else:
        mine = read_labels(a.sheet)
        other = read_labels(a.other) if a.other else {c["id"]: c["label"] for c in json.loads((Path(a.data) / "claims.json").read_text(encoding="utf-8"))}
        r = agreement(mine, other)
        print(f"n={r['n_compared']} accuracy={r['accuracy']:.3f} kappa={r['kappa']:.3f} disagreements={r['disagreements']}")


if __name__ == "__main__":
    main()
