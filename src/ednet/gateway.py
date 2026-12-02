"""The single chokepoint to any external model (chat and embeddings).

Order of operations (each step fails closed): mask PII -> leak check -> resource limits ->
cache lookup -> provider call with bounded retries -> record usage -> audit -> token check
-> unmask (never for agent principals, which only ever see masked text).
Providers are injected, so tests and the offline demo need no network or SDK.
"""

from __future__ import annotations

import hashlib
import json
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Iterator

from .audit import AuditLog
from .budget import BudgetExceeded, SpendLedger, UsageMeter, approx_tokens
from .identity import Principal
from .pii import PIIMasker, PIIVault, TokenCheck


@dataclass(frozen=True)
class LLMRequest:
    model: str  # namespaced "provider:model"
    system: str
    user: str
    max_tokens: int = 1024
    label: str = "default"
    effort: str | None = None


@dataclass(frozen=True)
class LLMResponse:
    text: str
    input_tokens: int
    output_tokens: int
    truncated: bool = False  # stopped because max_tokens was reached


@dataclass(frozen=True)
class EmbedResult:
    vectors: list[list[float]]
    input_tokens: int


class TransientProviderError(Exception):
    pass


class GatewayBlocked(Exception):
    """The request was refused before reaching the provider (PII or leak-check failure)."""


class ReplayMiss(Exception):
    pass


@dataclass
class Session:
    session_id: str
    vault: PIIVault


@dataclass
class GatewayResult:
    output: str
    masked_output: str
    response: LLMResponse
    cost_usd: float
    cache_hit: bool
    token_check: TokenCheck


@dataclass
class EmbedGatewayResult:
    vectors: list[list[float]]
    input_tokens: int
    cost_usd: float
    cache_hit: bool


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_CACHE_NS: "ContextVar[str]" = ContextVar("cache_namespace", default="")


@contextmanager
def cache_namespace(ns: str) -> Iterator[None]:
    """Requests made inside this block are recorded under their own key space.

    Used for repeated experiment runs: without it, run 2 of the same request would replay run 1 and the
    'three runs' would be one run copied three times. Within one namespace identical requests still replay
    (e.g. configurations that share the same agent trajectory)."""
    token = _CACHE_NS.set(ns)
    try:
        yield
    finally:
        _CACHE_NS.reset(token)


class RecordReplayCache:
    """mode: 'off' | 'record' (call and store) | 'replay' (never call; miss raises).

    Storage is append-only JSON Lines (``<path>.jsonl``, one entry per line), so recording costs one short write per
    call instead of rewriting the whole cache. A legacy single-JSON cache at ``path`` is still read."""

    def __init__(self, mode: str = "off", path: str | Path | None = None) -> None:
        if mode not in {"off", "record", "replay"}:
            raise ValueError(f"unknown cache mode {mode!r}")
        self.mode = mode
        self._path = Path(path) if path else None
        self._data: dict[str, dict] = {}
        if self._path and self._path.exists():
            self._data = json.loads(self._path.read_text(encoding="utf-8"))
        self._log = self._path.with_suffix(".jsonl") if self._path else None
        if self._log and self._log.exists():
            for line in self._log.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:  # a line cut by a crash is skipped; that call is simply paid again
                        continue
                    self._data[rec["k"]] = rec["v"]

    def __len__(self) -> int:
        return len(self._data)

    # generic JSON layer
    def get_json(self, key: str) -> dict | None:
        if self.mode == "off":
            return None
        hit = self._data.get(key)
        if hit is None and self.mode == "replay":
            raise ReplayMiss("no recorded response for this masked request")
        return hit

    def put_json(self, key: str, value: dict) -> None:
        if self.mode != "record":
            return
        self._data[key] = value
        if self._log:
            self._log.parent.mkdir(parents=True, exist_ok=True)
            with self._log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"k": key, "v": value}, ensure_ascii=False) + "\n")

    # chat layer
    @staticmethod
    def key(req: LLMRequest) -> str:
        return _sha(
            json.dumps(
                {"model": req.model, "system": req.system, "user": req.user, "max_tokens": req.max_tokens, "effort": req.effort,
                 **({"ns": _CACHE_NS.get()} if _CACHE_NS.get() else {})},
                sort_keys=True,
                ensure_ascii=False,
            )
        )

    def get(self, req: LLMRequest) -> LLMResponse | None:
        hit = self.get_json(self.key(req))
        return LLMResponse(**hit) if hit is not None else None

    def put(self, req: LLMRequest, resp: LLMResponse) -> None:
        self.put_json(
            self.key(req),
            {
                "text": resp.text,
                "input_tokens": resp.input_tokens,
                "output_tokens": resp.output_tokens,
                "truncated": resp.truncated,
            },
        )


Provider = Callable[[LLMRequest], LLMResponse]
Embedder = Callable[[str, list[str]], EmbedResult]  # (bare model name, texts)


def _call_with_retries(fn, max_retries: int, sleep, audit: AuditLog, actor: Principal, subject: str):
    attempt = 0
    while True:
        try:
            return fn()
        except TransientProviderError:
            attempt += 1
            if attempt > max_retries:
                audit.append(actor.user_id, "gateway.provider_failed", subject, {"attempts": attempt})
                raise
            sleep(min(2 ** attempt, 30))  # rate limits can need tens of seconds


class LLMGateway:
    def __init__(
        self,
        provider: Provider,
        masker: PIIMasker,
        ledger: SpendLedger,
        audit: AuditLog,
        cache: RecordReplayCache | None = None,
        max_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
        meter: UsageMeter | None = None,
    ) -> None:
        self._provider = provider
        self._masker = masker
        self._ledger = ledger
        self._meter = meter
        self._audit = audit
        self._cache = cache if cache is not None else RecordReplayCache("off")
        self._max_retries = max_retries
        self._sleep = sleep

    def complete(self, req: LLMRequest, session: Session, actor: Principal, unmask: bool = True) -> GatewayResult:
        # 1-2. mask and leak-check (fail closed)
        try:
            masked = replace(
                req,
                system=self._masker.mask(req.system, session.vault),
                user=self._masker.mask(req.user, session.vault),
            )
            self._masker.assert_clean(masked.system + "\n" + masked.user)
        except Exception as exc:
            self._audit.append(actor.user_id, "gateway.blocked", session.session_id, {"reason": type(exc).__name__})
            raise GatewayBlocked(f"request blocked before leaving the system: {exc}") from exc

        masked_input = masked.system + "\n" + masked.user
        input_sha = _sha(masked_input)

        # 3. resource limits (worst case: input estimate + max output) -- before any provider call
        try:
            est = self._ledger.check(req.model, approx_tokens(masked_input), req.max_tokens)
            if self._meter is not None:
                self._meter.check(est)
        except BudgetExceeded as exc:
            self._audit.append(actor.user_id, "gateway.budget_stop", session.session_id, {"model": req.model, "limit": exc.kind})
            raise

        # 4. cache (replay mode never reaches the provider)
        resp = self._cache.get(masked)
        cache_hit = resp is not None
        cost = 0.0

        # 5. provider with bounded retries on transient errors only
        if resp is None:
            resp = _call_with_retries(
                lambda: self._provider(masked), self._max_retries, self._sleep, self._audit, actor, session.session_id
            )
            self._cache.put(masked, resp)
            cost = self._ledger.record(req.model, resp.input_tokens, resp.output_tokens, req.label)
            if self._meter is not None:
                self._meter.record(cost)

        # 6. audit (masked-input hash only; never raw text)
        self._audit.append(
            actor.user_id,
            "llm.call",
            session.session_id,
            {
                "model": req.model,
                "label": req.label,
                "effort": req.effort,
                "input_tokens": resp.input_tokens,
                "output_tokens": resp.output_tokens,
                "truncated": resp.truncated,
                "cost_usd": round(cost, 8),
                "cache_hit": cache_hit,
                "masked_input_sha256": input_sha,
                "pii_token_counts": session.vault.stats(),
            },
        )

        # 7. token integrity and unmask (agents never see unmasked text)
        token_check = session.vault.check_tokens(masked_input, resp.text)
        can_unmask = unmask and not actor.is_agent
        output = session.vault.unmask(resp.text) if can_unmask else resp.text
        return GatewayResult(output, resp.text, resp, cost, cache_hit, token_check)


class EmbeddingGateway:
    """Same guarantees for embedding calls: text is masked, leak-checked and budgeted first.

    Note for retrieval: masked tokens are only comparable across texts that share a vault, so the
    caller must pass a corpus-level vault (not a per-chat one) when indexing documents and queries.
    """

    def __init__(
        self,
        embedders: dict[str, Embedder],
        masker: PIIMasker,
        ledger: SpendLedger,
        audit: AuditLog,
        cache: RecordReplayCache | None = None,
        max_retries: int = 2,
        sleep: Callable[[float], None] = time.sleep,
        meter: UsageMeter | None = None,
    ) -> None:
        self._embedders = embedders
        self._masker = masker
        self._ledger = ledger
        self._meter = meter
        self._audit = audit
        self._cache = cache if cache is not None else RecordReplayCache("off")
        self._max_retries = max_retries
        self._sleep = sleep

    def embed(self, model_id: str, texts: list[str], session: Session, actor: Principal, label: str = "embed") -> EmbedGatewayResult:
        provider, _, bare = model_id.partition(":")
        try:
            masked = [self._masker.mask(t, session.vault) for t in texts]
            self._masker.assert_clean("\n".join(masked))
        except Exception as exc:
            self._audit.append(actor.user_id, "gateway.blocked", session.session_id, {"reason": type(exc).__name__, "kind": "embed"})
            raise GatewayBlocked(f"embedding request blocked: {exc}") from exc

        joined = "\n".join(masked)
        try:
            est = self._ledger.check(model_id, approx_tokens(joined), 0)
            if self._meter is not None:
                self._meter.check(est)
        except BudgetExceeded as exc:
            self._audit.append(actor.user_id, "gateway.budget_stop", session.session_id, {"model": model_id, "kind": "embed", "limit": exc.kind})
            raise

        key = _sha(json.dumps({"model": model_id, "texts": masked}, ensure_ascii=False))
        hit = self._cache.get_json(key)
        cache_hit = hit is not None
        cost = 0.0
        if hit is not None:
            result = EmbedResult(hit["vectors"], hit["input_tokens"])
        else:
            embedder = self._embedders.get(provider)
            if embedder is None:
                raise KeyError(f"no embedder registered for provider {provider!r}")
            result = _call_with_retries(
                lambda: embedder(bare, masked), self._max_retries, self._sleep, self._audit, actor, session.session_id
            )
            self._cache.put_json(key, {"vectors": result.vectors, "input_tokens": result.input_tokens})
            cost = self._ledger.record(model_id, result.input_tokens, 0, label)
            if self._meter is not None:
                self._meter.record(cost)

        self._audit.append(
            actor.user_id,
            "embed.call",
            session.session_id,
            {
                "model": model_id,
                "n_texts": len(texts),
                "input_tokens": result.input_tokens,
                "cost_usd": round(cost, 8),
                "cache_hit": cache_hit,
                "masked_input_sha256": _sha(joined),
            },
        )
        return EmbedGatewayResult(result.vectors, result.input_tokens, cost, cache_hit)
