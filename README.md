# EdNet Copilot (thesis prototype)

A governed agent for education-network management. Tài liệu thiết kế và bằng chứng: [docs/](docs/README.md).

## Status: walking skeleton of the governance core only

Implemented and tested offline (no network, no API key, no third-party runtime dependency):

| Module | What it enforces |
|---|---|
| `ednet.gateway` | The only path to an external LLM: mask PII, leak check, budget check, cache/replay, bounded retries, audit, token integrity check. Agents only ever receive masked text. |
| `ednet.pii` | Regex + known-people directory (case- and diacritic-insensitive), consistent reversible tokens, TTL vault, canary and residual-PII checks. Fail-closed. |
| `ednet.approval` | State machine `DRAFT -> VERIFIED -> PENDING_REVIEW -> APPROVED -> RELEASED`; the agent has no release path; requester != reviewer; released content must equal approved content; refused attempts are audited. |
| `ednet.audit` | Hash-chained, tamper-evident event log (in-memory and SQLite with append-only triggers). |
| `ednet.budget` | Spend ledger with a hard cap; unknown model prices fail closed. Model ids are namespaced (`openai:...`, `anthropic:...`). |
| `ednet.models` | Model roles (`agent`, `judge`, `embed`) from env; swap OpenAI/Anthropic roles by config only. |
| `ednet.providers` | Thin OpenAI (Responses API, `store=False`) and Anthropic adapters, embedder, router; refusals and truncation surfaced; no temperature sent. |
| `ednet.ner_vi` | Optional Vietnamese person-name layer using `underthesea` (PER only, >= 2 words). |

Not implemented yet: agent loop, tools/MCP servers, verifier, retrieval/memory, web UI, domain packs, Postgres, vault encryption, concurrency control. See [docs/design/DESIGN.md](docs/design/DESIGN.md) section 18.1 for the scope tiers.

## Run the tests

```bash
make setup   # uv venv + editable install with pytest
make test
```

Optional extras: `uv pip install -e ".[providers,ner]"` (OpenAI/Anthropic SDKs, underthesea). No test calls the network; real provider calls need keys in `.env` (see `.env.example`).

Prices in `src/ednet/budget.py` come from API docs cached 2026-11-03 and must be re-verified before any experiment.
