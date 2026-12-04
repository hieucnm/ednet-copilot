#!/bin/sh
# Test-set experiments, small corpus (seed 8). Resumable: run again to continue.
set -e
cd "$(dirname "$0")/../.."
export BUDGET_CAP_USD=4.0
PY=.venv/bin/python
R=runs/test_s8
QA="single_doc multi_doc kpi multi_step unanswerable knowledge"
echo "== E1 small (C0..C3 x3 + F1 x3) $(date)"
$PY -m ednet.harness e1 --data data/mstn_s8 --runs-dir $R --runs 3 --out-name e1
echo "== extras: bm25-only $(date)"
$PY -m ednet.harness e1 --data data/mstn_s8 --runs-dir $R --runs 1 --configs C1 C2 --retrieval bm25 --types $QA --out-name e1_bm25
echo "== extras: vector-only $(date)"
$PY -m ednet.harness e1 --data data/mstn_s8 --runs-dir $R --runs 1 --configs C1 C2 --retrieval vector --types $QA --out-name e1_vector
echo "== extras: PII masking off $(date)"
$PY -m ednet.harness e1 --data data/mstn_s8 --runs-dir $R --runs 1 --configs C2 --pii off --types $QA --out-name e1_nopii
echo "== E2 claim bank $(date)"
$PY -m ednet.harness e2 --data data/mstn_s8 --runs-dir $R --modes M1 M2 M3 --judge-extra openai:gpt-6-luna openai:gpt-6.1-terra --out-name e2
echo "== done $(date)"
