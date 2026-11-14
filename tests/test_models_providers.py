from types import SimpleNamespace as NS

import pytest

from ednet.audit import AuditLog
from ednet.budget import BudgetExceeded, SpendLedger
from ednet.gateway import (
    EmbeddingGateway,
    EmbedResult,
    GatewayBlocked,
    LLMGateway,
    LLMRequest,
    RecordReplayCache,
    ReplayMiss,
    Session,
    TransientProviderError,
)
from ednet.identity import ROLE_COORDINATOR, Principal
from ednet.models import ModelRoles, parse_spec
from ednet.pii import PIIMasker, PIIVault, Person
from ednet.providers import (
    ProviderRefusal,
    RoutingProvider,
    UnknownProvider,
    anthropic_adapter,
    default_router,
    openai_adapter,
    openai_embedder,
)

HUMAN = Principal("alice", ROLE_COORDINATOR)


# ----------------------------------------------------------------------- roles
def test_parse_spec_variants():
    assert parse_spec("openai:gpt-6-luna").id == "openai:gpt-6-luna"
    s = parse_spec("anthropic:claude-sonnet-5-5@high")
    assert (s.provider, s.model, s.effort) == ("anthropic", "claude-sonnet-5-5", "high")


@pytest.mark.parametrize("bad", ["gpt-6-luna", "mistral:x", "openai:", "openai:gpt-6-luna@turbo"])
def test_parse_spec_rejects_bad_input(bad):
    with pytest.raises(ValueError):
        parse_spec(bad)


def test_defaults_and_role_swap_by_env_only():
    d = ModelRoles.from_env({})
    assert d.agent.provider == "openai" and d.judge.provider == "anthropic" and d.embed.provider == "openai"
    swapped = ModelRoles.from_env({"MODEL_AGENT": "anthropic:claude-sonnet-5-5", "MODEL_JUDGE": "openai:gpt-6.1-sol@low"})
    assert swapped.agent.provider == "anthropic" and swapped.judge.id == "openai:gpt-6.1-sol" and swapped.judge.effort == "low"


# ----------------------------------------------------------------------- openai adapter
class FakeOpenAI:
    def __init__(self, text="hello", status="completed", reason=None, raises=None):
        self.kwargs = None
        self.raises = raises
        resp = NS(
            output_text=text,
            status=status,
            incomplete_details=NS(reason=reason) if reason else None,
            usage=NS(input_tokens=120, output_tokens=30),
        )
        self.responses = NS(create=self._create)
        self._resp = resp
        self.embeddings = NS(create=self._embed)

    def _create(self, **kw):
        self.kwargs = kw
        if self.raises:
            raise self.raises
        return self._resp

    def _embed(self, **kw):
        self.kwargs = kw
        data = [NS(index=1, embedding=[0.0, 1.0]), NS(index=0, embedding=[1.0, 0.0])]  # out of order on purpose
        return NS(data=data, usage=NS(prompt_tokens=7))


def test_openai_adapter_sends_expected_arguments_and_never_stores():
    fake = FakeOpenAI()
    req = parse_spec("openai:gpt-6-luna@low").request("sys", "usr", max_tokens=300)
    resp = openai_adapter(fake)("gpt-6-luna", req)
    assert fake.kwargs == dict(
        model="gpt-6-luna", instructions="sys", input="usr", max_output_tokens=300, store=False, reasoning={"effort": "low"}
    )
    assert (resp.text, resp.input_tokens, resp.output_tokens, resp.truncated) == ("hello", 120, 30, False)


def test_openai_adapter_omits_reasoning_when_no_effort_and_never_sends_temperature():
    fake = FakeOpenAI()
    openai_adapter(fake)("gpt-6-luna", LLMRequest("openai:gpt-6-luna", "s", "u"))
    assert "reasoning" not in fake.kwargs and "temperature" not in fake.kwargs


def test_openai_adapter_flags_truncation():
    fake = FakeOpenAI(status="incomplete", reason="max_output_tokens")
    assert openai_adapter(fake)("m", LLMRequest("openai:m", "s", "u")).truncated is True


def test_transient_errors_are_translated_other_errors_propagate():
    class RateLimitError(Exception): ...

    class BadRequestError(Exception): ...

    with pytest.raises(TransientProviderError):
        openai_adapter(FakeOpenAI(raises=RateLimitError("429")))("m", LLMRequest("openai:m", "s", "u"))
    with pytest.raises(BadRequestError):
        openai_adapter(FakeOpenAI(raises=BadRequestError("400")))("m", LLMRequest("openai:m", "s", "u"))


def test_openai_embedder_orders_vectors_by_index():
    fake = FakeOpenAI()
    res = openai_embedder(fake)("text-embedding-3-small", ["a", "b"])
    assert res.vectors == [[1.0, 0.0], [0.0, 1.0]] and res.input_tokens == 7
    assert fake.kwargs == {"model": "text-embedding-3-small", "input": ["a", "b"]}


# ----------------------------------------------------------------------- anthropic adapter
class FakeAnthropic:
    def __init__(self, blocks=None, stop="end_turn"):
        self.kwargs = None
        blocks = blocks if blocks is not None else [NS(type="text", text="hi "), NS(type="thinking"), NS(type="text", text="there")]
        self._r = NS(content=blocks, stop_reason=stop, usage=NS(input_tokens=50, output_tokens=9))
        self.messages = NS(create=self._create)

    def _create(self, **kw):
        self.kwargs = kw
        return self._r


def test_anthropic_adapter_joins_text_blocks_and_passes_effort():
    fake = FakeAnthropic()
    req = parse_spec("anthropic:claude-haiku-5-5@low").request("sys", "usr", max_tokens=200)
    resp = anthropic_adapter(fake)("claude-haiku-5-5", req)
    assert resp.text == "hi there" and (resp.input_tokens, resp.output_tokens) == (50, 9)
    assert fake.kwargs["system"] == "sys" and fake.kwargs["messages"] == [{"role": "user", "content": "usr"}]
    assert fake.kwargs["output_config"] == {"effort": "low"} and "temperature" not in fake.kwargs


def test_anthropic_refusal_fails_closed_and_truncation_is_flagged():
    with pytest.raises(ProviderRefusal):
        anthropic_adapter(FakeAnthropic(stop="refusal"))("m", LLMRequest("anthropic:m", "s", "u"))
    assert anthropic_adapter(FakeAnthropic(stop="max_tokens"))("m", LLMRequest("anthropic:m", "s", "u")).truncated


# ----------------------------------------------------------------------- routing and swap
def test_routing_by_prefix_and_unknown_provider():
    oa, an = FakeOpenAI(text="from-openai"), FakeAnthropic()
    router = default_router({"openai": oa, "anthropic": an})
    assert router(LLMRequest("openai:gpt-6-luna", "s", "u")).text == "from-openai"
    assert router(LLMRequest("anthropic:claude-haiku-5-5", "s", "u")).text == "hi there"
    assert oa.kwargs["model"] == "gpt-6-luna" and an.kwargs["model"] == "claude-haiku-5-5"  # bare model names
    with pytest.raises(UnknownProvider):
        router(LLMRequest("mistral:x", "s", "u"))


def make_gateway(clients, cache=None, cap=1.0):
    audit = AuditLog()
    gw = LLMGateway(default_router(clients), PIIMasker(people=[Person("Nguyễn Văn An")]), SpendLedger(cap), audit, cache=cache, sleep=lambda s: None)
    return gw, audit, Session("s", PIIVault())


@pytest.mark.parametrize("agent,judge", [("openai:gpt-6-luna", "anthropic:claude-haiku-5-5"), ("anthropic:claude-haiku-5-5", "openai:gpt-6-luna")])
def test_same_code_runs_with_roles_swapped(agent, judge):
    clients = {"openai": FakeOpenAI(text="ok-oa"), "anthropic": FakeAnthropic()}
    gw, audit, sess = make_gateway(clients)
    roles = ModelRoles.from_env({"MODEL_AGENT": agent, "MODEL_JUDGE": judge})
    a = gw.complete(roles.agent.request("s", "Nguyễn Văn An wrote this", label="agent"), sess, HUMAN)
    j = gw.complete(roles.judge.request("s", "judge this", label="judge"), sess, HUMAN)
    assert a.cost_usd > 0 and j.cost_usd > 0
    assert {e.payload["model"] for e in audit.events() if e.action == "llm.call"} == {agent, judge}
    assert "Nguyễn Văn An" not in (clients["openai"].kwargs or {}).get("input", "") + str((clients["anthropic"].kwargs or {}).get("messages", ""))


# ----------------------------------------------------------------------- embedding gateway
class FakeEmbedder:
    def __init__(self):
        self.calls = []

    def __call__(self, model, texts):
        self.calls.append((model, list(texts)))
        return EmbedResult([[float(len(t))] for t in texts], input_tokens=10 * len(texts))


def embed_gw(cache=None, cap=1.0, masker=None):
    emb = FakeEmbedder()
    audit = AuditLog()
    gw = EmbeddingGateway({"openai": emb}, masker or PIIMasker(people=[Person("Nguyễn Văn An")]), SpendLedger(cap), audit, cache=cache, sleep=lambda s: None)
    return gw, emb, audit, Session("s", PIIVault())


def test_embeddings_are_masked_costed_and_audited():
    gw, emb, audit, sess = embed_gw()
    res = gw.embed("openai:text-embedding-3-small", ["Nguyễn Văn An ký MOU", "mail an@x.org"], sess, HUMAN)
    sent = " ".join(emb.calls[0][1])
    assert "Nguyễn" not in sent and "an@x.org" not in sent and "<PERSON_1>" in sent
    assert res.input_tokens == 20 and res.cost_usd == pytest.approx(20 * 0.02 / 1e6)
    assert audit.events()[-1].action == "embed.call" and audit.verify().ok


def test_embedding_canary_and_budget_block_before_provider():
    gw, emb, audit, sess = embed_gw(masker=PIIMasker(canaries=["CANARY-1"]))
    with pytest.raises(GatewayBlocked):
        gw.embed("openai:text-embedding-3-small", ["has CANARY-1"], sess, HUMAN)
    gw2, emb2, _, sess2 = embed_gw(cap=1e-12)
    with pytest.raises(BudgetExceeded):
        gw2.embed("openai:text-embedding-3-small", ["text"], sess2, HUMAN)
    assert emb.calls == [] and emb2.calls == []


def test_embedding_record_replay():
    cache = RecordReplayCache("record")
    gw, emb, _, sess = embed_gw(cache=cache)
    first = gw.embed("openai:text-embedding-3-small", ["alpha"], sess, HUMAN)
    cache.mode = "replay"
    gw2, emb2, _, sess2 = embed_gw(cache=cache)
    second = gw2.embed("openai:text-embedding-3-small", ["alpha"], sess2, HUMAN)
    assert second.cache_hit and second.cost_usd == 0 and second.vectors == first.vectors and emb2.calls == []
    with pytest.raises(ReplayMiss):
        gw2.embed("openai:text-embedding-3-small", ["beta"], sess2, HUMAN)
