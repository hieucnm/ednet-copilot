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
    a = ap.parse_args()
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
