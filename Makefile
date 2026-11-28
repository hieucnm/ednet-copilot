.PHONY: setup test data pilot e1 e2 e3 e5 labels web-install web-build demo serve

PY = .venv/bin/python

setup:
	uv venv --python 3.12 .venv
	uv pip install --python $(PY) -e ".[dev,providers,ner,docs,web]"

test:
	$(PY) -m pytest

# deterministic synthetic network (fictional): small corpus and a large one for the long-context crossover
data:
	PYTHONPATH=src $(PY) -m ednet.scenario --seed 7 --meetings 8 --out data/mstn
	PYTHONPATH=src $(PY) -m ednet.scenario --seed 7 --meetings 40 --out data/mstn_large
	# held-out test set (final numbers only; seed 7 is the development set)
	PYTHONPATH=src $(PY) -m ednet.scenario --seed 8 --meetings 8 --task-scale 2 --out data/mstn_s8
	PYTHONPATH=src $(PY) -m ednet.scenario --seed 8 --meetings 40 --task-scale 2 --out data/mstn_s8_large

# real provider calls (need keys in .env); the pilot is small and prints real token usage and cost
pilot:
	$(PY) -m ednet.harness pilot

e1:
	$(PY) -m ednet.harness e1 --runs 3

e3:
	$(PY) -m ednet.attacks

e5:
	$(PY) -m ednet.ethics_audit --data data/mstn_s8 --out runs/e5

labels:
	$(PY) -m ednet.labeling export --n 60

e2:
	$(PY) -m ednet.harness e2 --modes M1 M2 M3

web-install:
	cd web && npm install

web-build:
	cd web && npm run build

# offline demo: rule-based stand-in model, no network, nothing spent
demo: web-build
	PYTHONPATH=src $(PY) -m ednet.server --demo --port 8000

# real providers from .env (LLM_CACHE_MODE=replay serves recorded runs offline)
serve: web-build
	$(PY) -m ednet.server --port 8000
