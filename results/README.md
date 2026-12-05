# Experiment results

Raw result rows of the thesis experiments, so every number in Chapter 4 can be checked and recomputed without
calling any model API. All data is synthetic and fictional (see `src/ednet/scenario.py`); prompts in the caches are
already PII-masked.

| Folder | What | Thesis |
|---|---|---|
| `test_small/e1/e1.jsonl` | E1 on the test set (seed 8), small corpus: C0, C0b, C1, C2, C3 × 3 runs, and F1 minutes drafting × 3 | E1 result tables and text |
| `test_large/e1/e1.jsonl` | E1 on the test set, large corpus (40 meetings): C0–C3 × 3 runs | E1 result tables |
| `test_small/e1_bm25`, `e1_vector`, `e1_nopii` | E1 ablations (one run): keyword-only and vector-only retrieval; PII masking off | E1 "additional measurements" |
| `test_small/e2/e2.jsonl` | E2: verifier modes M1/M2/M3 on the 155 labelled claims | Table E2 (test set) |
| `test_small/e2_natural/e2_natural.jsonl` | E2: verifier modes on 100 natural claims against the reference labels | Table E2 (natural claims) |
| `test_small/labels/` | Natural-claims sheet (blind), its key, the reference labels by `claude-sonnet-5-5`, and the 40-answer scorer check | E2, threats to validity |
| `test_small/e3/` | E3: attack suite (`attacks.jsonl`), live susceptibility (`live.jsonl`), PII masking (`pii.jsonl`) | E3 tables |
| `e4/` | E4: ethics checklist audit on the test set | E4 table |
| `dev/` | Development-set runs (seed 7) that motivated design changes | "Changes from the development set" |
| `*_discarded_cap1200/` | First E1 rows on the test set, discarded because a 1,200-token output cap cut long answers; kept for transparency | Chapter 4, setup |

The test-set E1 rows (main runs and the three ablations) are scored with scorer version 5: the test set contained
refusal phrasings the development set did not have ("không ấn định hạn", "do not provide", typographic apostrophes),
so the refusal detector was extended and the recorded answers were re-scored for every configuration alike with
`python -m ednet.analysis rescore <file>` (no model call; only `success` of unanswerable tasks, `hedged` and
`false_refusal` change). Development-set and discarded rows keep the scorer version they were run with.

`spend.json` and `log.txt` record the cost and console output of each run; `run_small.sh` / `run_large.sh` are the
exact commands.

## Recomputing the tables without API calls

```sh
make setup
mkdir -p runs/test_s8 runs/test_s8_large
gunzip -c results/test_small/llm_cache.jsonl.gz > runs/test_s8/llm_cache.jsonl
gunzip -c results/test_large/llm_cache.jsonl.gz > runs/test_s8_large/llm_cache.jsonl
# summary tables straight from the rows
cp -r results/test_small/* runs/test_s8/ && cp -r results/test_large/* runs/test_s8_large/
.venv/bin/python runs/test_s8/summarize.py
# or re-run an experiment in replay mode: every model call is served from the cache, nothing is sent
LLM_CACHE_MODE=replay sh runs/test_s8/run_small.sh
```

Model sampling is not deterministic, so re-running with live API calls gives new samples; replay mode reproduces the
recorded ones exactly.
