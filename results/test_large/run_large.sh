#!/bin/sh
# Test-set E1 on the large corpus (seed 8, 40 meetings). QA tasks only. Resumable.
set -e
cd "$(dirname "$0")/../.."
export BUDGET_CAP_USD=3.0
PY=.venv/bin/python
echo "== E1 large (C0..C3 x3) $(date)"
$PY -m ednet.harness e1 --data data/mstn_s8_large --runs-dir runs/test_s8_large --runs 3 --types single_doc multi_doc kpi multi_step unanswerable knowledge --out-name e1
echo "== done $(date)"
