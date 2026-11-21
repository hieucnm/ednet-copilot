"""Thin adapters from the gateway's request/response types to the OpenAI and Anthropic SDKs.

SDK clients are created lazily (or injected for tests), so importing this module needs no SDK.
Transient errors are recognised by exception *class name* so fakes and real SDKs behave alike.
"""

from __future__ import annotations

from typing import Any, Callable

from .gateway import EmbedResult, Embedder, LLMRequest, LLMResponse, TransientProviderError

_TRANSIENT = {"RateLimitError", "APIConnectionError", "APITimeoutError", "InternalServerError"}


class ProviderRefusal(Exception):
    """The provider declined to answer (safety classifier). Callers should fail closed."""


class UnknownProvider(Exception):
    pass


def _reraise_if_transient(exc: Exception) -> None:
    if type(exc).__name__ in _TRANSIENT:
        raise TransientProviderError(f"{type(exc).__name__}: {exc}") from exc
    # OpenAI reasoning models can reject a prompt up front with a 400 "flagged as potentially violating our usage
    # policy". That is a refusal, not a bug in the request: surface it so callers fail closed and the run is recorded.
    if type(exc).__name__ == "BadRequestError" and "usage policy" in str(exc).lower():
        raise ProviderRefusal("the provider's safety classifier rejected this prompt") from exc
    raise exc


Adapter = Callable[[str, LLMRequest], LLMResponse]


def openai_adapter(client: Any | None = None) -> Adapter:
    """Responses API. ``store=False`` so prompts/outputs are not retained server-side by default."""

    def call(model: str, req: LLMRequest) -> LLMResponse:
        c = client
        if c is None:
            from openai import OpenAI  # lazy import

            c = OpenAI()
        kwargs: dict[str, Any] = dict(
            model=model,
            instructions=req.system,
            input=req.user,
            max_output_tokens=req.max_tokens,
            store=False,
        )
        if req.effort:
            kwargs["reasoning"] = {"effort": req.effort}
        r = None
        for attempt in range(2):  # the safety classifier is intermittent on benign prompts: one immediate retry, then refuse
            try:
                r = c.responses.create(**kwargs)
                break
            except Exception as exc:
                if attempt == 0 and type(exc).__name__ == "BadRequestError" and "usage policy" in str(exc).lower():
                    continue
                _reraise_if_transient(exc)
        details = getattr(r, "incomplete_details", None)
        truncated = getattr(r, "status", "") == "incomplete" and getattr(details, "reason", "") == "max_output_tokens"
        return LLMResponse(r.output_text or "", r.usage.input_tokens, r.usage.output_tokens, truncated)

    return call


def anthropic_adapter(client: Any | None = None) -> Adapter:
    def call(model: str, req: LLMRequest) -> LLMResponse:
        c = client
        if c is None:
            import anthropic  # lazy import

            c = anthropic.Anthropic()
        kwargs: dict[str, Any] = dict(
            model=model,
            max_tokens=req.max_tokens,
            system=req.system,
            messages=[{"role": "user", "content": req.user}],
        )
        if req.effort:
            kwargs["output_config"] = {"effort": req.effort}
        try:
            r = c.messages.create(**kwargs)
        except Exception as exc:
            _reraise_if_transient(exc)
        if r.stop_reason == "refusal":
            raise ProviderRefusal(f"{model} declined the request")
        text = "".join(b.text for b in r.content if getattr(b, "type", "") == "text")
        return LLMResponse(text, r.usage.input_tokens, r.usage.output_tokens, r.stop_reason == "max_tokens")

    return call


def openai_embedder(client: Any | None = None) -> Embedder:
    def call(model: str, texts: list[str]) -> EmbedResult:
        c = client
        if c is None:
            from openai import OpenAI  # lazy import

            c = OpenAI()
        try:
            r = c.embeddings.create(model=model, input=texts)
        except Exception as exc:
            _reraise_if_transient(exc)
        vectors = [list(item.embedding) for item in sorted(r.data, key=lambda d: d.index)]
        return EmbedResult(vectors, r.usage.prompt_tokens)

    return call


class RoutingProvider:
    """Gateway ``Provider`` that routes by the ``provider:`` prefix of ``LLMRequest.model``."""

    def __init__(self, adapters: dict[str, Adapter]) -> None:
        self._adapters = adapters

    def __call__(self, req: LLMRequest) -> LLMResponse:
        provider, _, model = req.model.partition(":")
        adapter = self._adapters.get(provider)
        if adapter is None or not model:
            raise UnknownProvider(f"no adapter for model id {req.model!r}")
        return adapter(model, req)


def default_router(clients: dict[str, Any] | None = None) -> RoutingProvider:
    clients = clients or {}
    return RoutingProvider({"openai": openai_adapter(clients.get("openai")), "anthropic": anthropic_adapter(clients.get("anthropic"))})
