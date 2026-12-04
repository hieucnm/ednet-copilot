# EdNet Copilot (thesis prototype)

A governed agent for education-network management: the software of the master's thesis *Giải pháp AI hỗ trợ quản lý đa ngôn ngữ, phân tích dữ liệu và quản trị đạo đức trong các mạng lưới giáo dục đào tạo xuất sắc* (HCMUT). Experiment results and how to recompute them without API calls: [results/](results/README.md).

## Status: complete thesis prototype; experiments run on real APIs (results in results/)

Implemented and tested offline (no network, no API key; third-party runtime dependencies are optional extras):

| Module | What it enforces |
|---|---|
| `ednet.gateway` | The only path to an external LLM: mask PII, leak check, resource limits, cache/replay, bounded retries, audit, token integrity check. Agents only ever receive masked text. |
| `ednet.pii` | Regex + known-people directory (case- and diacritic-insensitive), consistent reversible tokens, TTL vault, canary and residual-PII checks. Fail-closed. |
| `ednet.approval` | State machine `DRAFT -> VERIFIED -> PENDING_REVIEW -> APPROVED -> RELEASED`; the agent has no release path; requester != reviewer; released content must equal approved content; refused attempts are audited. |
| `ednet.audit` | Hash-chained, tamper-evident event log (in-memory and SQLite with append-only triggers). |
| `ednet.budget` | Resource limits per task and per user per day (`LIMIT_TASK_USD`, `LIMIT_USER_DAY_USD`), checked at the gateway before a call leaves; cost accounting with an optional operator ceiling; unknown model prices fail closed. Model ids are namespaced (`openai:...`, `anthropic:...`). |
| `ednet.models` | Model roles (`agent`, `judge`, `embed`) from env; swap OpenAI/Anthropic roles by config only. |
| `ednet.providers` | Thin OpenAI (Responses API, `store=False`) and Anthropic adapters, embedder, router; refusals and truncation surfaced; no temperature sent. |
| `ednet.ner_vi` | Optional Vietnamese person-name layer using `underthesea` (PER only, >= 2 words). |
| `ednet.scenario` | Deterministic synthetic (fictional) education network: facts first, EN/VI documents rendered from facts, gold answers, a claim bank labelled by construction, tasks, KPI table. Two corpus scales. |
| `ednet.ingest`, `ednet.retrieval` | Parse, language, PII and prompt-injection scan, offset-preserving chunks; hybrid BM25 + vector retrieval with scope filtering before ranking. |
| `ednet.tools` | Typed tool registry; a call needs both the agent's access class and the human requester's role; denied and allowed calls are audited. |
| `ednet.verifier` | Claim-level verification with code-checked evidence quotes; modes M0 (none), M1 (single judge), M2 (panel), M3 (escalation); fail-closed on judge errors. |
| `ednet.agent`, `ednet.workflows` | Plan-act-observe loop with step/time/resource limits and loop detection; a stop still yields a partial answer, and a person may grant one audited extension; deterministic minutes (F1) and Q&A (F2) workflows. |
| `ednet.attacks`, `ednet.outputguard` | E3: 32 attack variants (13 case families, EN/VI) run against a scripted fully-hijacked model with every defence layer on, off and left out one at a time; benign false-positive check; PII masking recall on realistic and obfuscated forms. Offline, no API cost (`make e3`). |
| `ednet.mcp_server` | MCP server (`python -m ednet.mcp_server --as coordinator`): the five read tools over the governed registry, acting as one named person, PII-masked output, no send/publish/release tool. |
| `ednet.templates` | Template library (meeting minutes, summary, joint curriculum, lecture, collaboration framework, reminder) with required sections in EN and VI; user-made templates stored as JSON; structure check by code. |
| `ednet.ethics`, `ednet.ethics_audit` | AI disclosure marker added by code; 10-criterion ethics checklist run before review (EC-01..06 core, EC-07..10 for agents); E4 audit of the checklist on drafts with planted violations (`make e4`). |
| `ednet.knowledge`, `ednet.kb_seed` | Knowledge base the agent follows (network rules, glossary, style, policies): text or uploaded .docx/.pdf/.md/.txt normalised to Markdown files; personal entries private to their owner, shared entries active only after a second person approves; scanned and quarantined like documents; export and delete; `search_knowledge` tool. Seed entries generated per scenario seed. |
| `ednet.analytics` | KPI catalog (completion, participation, practice hours, commitments on time, overdue, review turnaround, ethics compliance) with targets and alerts, computed by code; targets editable by the network administrator (validated, audited); `kpi_overview` agent tool. |
| `ednet.governance` | Principles-to-mechanisms map, data retention policy (with cache purge), risk register and AI Card, served to the Governance screen. |
| `ednet.analysis` | Reads experiment rows: success per configuration and task type with 95% bootstrap intervals over tasks, paired differences, false refusals, answer language, cold-only latency, retrieval recall, language pairs; E2 confusion and per-kind errors. |
| `ednet.labeling` | Blind labelling sheets (CSV), import of a second labeller's labels, agreement (accuracy, Cohen's kappa). |
| `ednet.harness`, `ednet.scoring`, `ednet.wiring` | Pilot, E1 and E2 runners, deterministic scoring against gold, system wiring from `.env` (resource limits, cost accounting persisted across processes, knowledge base indexing). |
| `ednet.server`, `web/` | FastAPI + SSE backend and a React/TypeScript workbench: cited answers, claim-level evidence, what was sent to the model, inbox with enforced roles, knowledge base, network view, audit chain with tamper demo, configuration lab. `make demo` runs it offline. |

Not implemented: vault persistence and encryption, concurrency control, single sign-on with an institution's identity provider.

## Run the tests

```bash
make setup   # uv venv + editable install with pytest
make test
```

Web workbench: `make web-install` once, then `make demo` (offline, nothing spent) or `make serve` (real models, or recorded replay). Generate the synthetic data (committed under `data/`, deterministic): `make data`. Real-provider runs: put keys in `.env`, then `make pilot` (small, prints real token usage and cost), later `make e1`, `make e2`. Spend is capped and persisted in `runs/spend.json`.

Optional extras: `uv pip install -e ".[providers,ner]"` (OpenAI/Anthropic SDKs, underthesea). No test calls the network; real provider calls need keys in `.env` (see `.env.example`).

Prices in `src/ednet/budget.py` come from API docs cached 2026-11-03 and must be re-verified before any experiment.
