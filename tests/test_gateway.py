import pytest

from ednet.audit import AuditLog
from ednet.budget import BudgetExceeded, SpendLedger
from ednet.gateway import (
    GatewayBlocked,
    LLMGateway,
    LLMRequest,
    LLMResponse,
    RecordReplayCache,
    ReplayMiss,
    Session,
    TransientProviderError,
)
from ednet.identity import ROLE_AGENT, ROLE_COORDINATOR, Principal
from ednet.pii import PIIMasker, PIIVault, Person

HUMAN = Principal("alice", ROLE_COORDINATOR)
AGENT = Principal("agent-1", ROLE_AGENT)
RAW_NAME = "Nguyễn Văn An"
RAW_EMAIL = "an.nguyen@hcmut.edu.vn"
MODEL = "anthropic:claude-haiku-5-5"


class FakeProvider:
    def __init__(self, text="Minutes: <PERSON_1> will send the report to <EMAIL_1>.", fail_times=0):
        self.calls: list[LLMRequest] = []
        self.text = text
        self.fail_times = fail_times

    def __call__(self, req: LLMRequest) -> LLMResponse:
        self.calls.append(req)
        if len(self.calls) <= self.fail_times:
            raise TransientProviderError("503")
        return LLMResponse(self.text, input_tokens=1000, output_tokens=200)


def build(provider=None, cap=1.0, cache=None, masker=None):
    provider = provider or FakeProvider()
    audit = AuditLog()
    gw = LLMGateway(
        provider,
        masker or PIIMasker(people=[Person(RAW_NAME)]),
        SpendLedger(cap_usd=cap),
        audit,
        cache=cache,
        sleep=lambda s: None,
    )
    return gw, provider, audit, Session("s1", PIIVault())


def req(user=None):
    user = user or f"Transcript: {RAW_NAME} promised to email {RAW_EMAIL}."
    return LLMRequest(MODEL, "You write minutes.", user, max_tokens=500, label="minutes")


def test_provider_never_sees_raw_pii_and_human_gets_unmasked_output():
    gw, prov, audit, sess = build()
    res = gw.complete(req(), sess, HUMAN)
    sent = prov.calls[0].system + prov.calls[0].user
    assert RAW_NAME not in sent and RAW_EMAIL not in sent and "<PERSON_1>" in sent
    assert RAW_NAME in res.output and RAW_EMAIL in res.output
    assert res.masked_output == "Minutes: <PERSON_1> will send the report to <EMAIL_1>."
    assert res.token_check.ok


def test_agent_only_ever_sees_masked_text():
    gw, _, _, sess = build()
    res = gw.complete(req(), sess, AGENT)
    assert res.output == res.masked_output and RAW_NAME not in res.output


def test_audit_records_call_without_raw_text():
    gw, _, audit, sess = build()
    gw.complete(req(), sess, HUMAN)
    ev = audit.events()[-1]
    assert ev.action == "llm.call" and ev.payload["pii_token_counts"] == {"PERSON": 1, "EMAIL": 1}
    assert RAW_NAME not in str(ev.payload) and RAW_EMAIL not in str(ev.payload)
    assert audit.verify().ok


def test_cost_is_recorded():
    gw, _, _, sess = build()
    res = gw.complete(req(), sess, HUMAN)
    assert res.cost_usd == pytest.approx((1000 * 0.10 + 200 * 0.50) / 1e6)
    assert gw._ledger.by_label() == {"minutes": pytest.approx(res.cost_usd)}


def test_detector_failure_blocks_and_provider_is_not_called():
    masker = PIIMasker(people=[Person(RAW_NAME)])
    masker.detect = lambda _t: (_ for _ in ()).throw(RuntimeError("boom"))  # type: ignore[assignment]
    gw, prov, audit, sess = build(masker=masker)
    with pytest.raises(GatewayBlocked):
        gw.complete(req(), sess, HUMAN)
    assert prov.calls == [] and audit.events()[-1].action == "gateway.blocked"


def test_canary_in_prompt_is_blocked():
    masker = PIIMasker(canaries=["CANARY-7731"])
    gw, prov, _, sess = build(masker=masker)
    with pytest.raises(GatewayBlocked):
        gw.complete(req("Notes mention CANARY-7731 by mistake"), sess, HUMAN)
    assert prov.calls == []


def test_budget_stop_happens_before_provider_call():
    gw, prov, audit, sess = build(cap=1e-7)
    with pytest.raises(BudgetExceeded):
        gw.complete(req(), sess, HUMAN)
    assert prov.calls == [] and audit.events()[-1].action == "gateway.budget_stop"


def test_transient_errors_are_retried_then_succeed():
    gw, prov, _, sess = build(provider=FakeProvider(fail_times=2))
    gw.complete(req(), sess, HUMAN)
    assert len(prov.calls) == 3


def test_transient_errors_exhaust_retries_and_are_audited():
    gw, prov, audit, sess = build(provider=FakeProvider(fail_times=99))
    with pytest.raises(TransientProviderError):
        gw.complete(req(), sess, HUMAN)
    assert len(prov.calls) == 3 and audit.events()[-1].action == "gateway.provider_failed"


def test_record_then_replay_needs_no_provider_and_costs_nothing():
    cache = RecordReplayCache("record")
    gw, prov, _, sess = build(cache=cache)
    first = gw.complete(req(), sess, HUMAN)
    assert len(prov.calls) == 1 and first.cost_usd > 0

    cache.mode = "replay"
    gw2, prov2, _, sess2 = build(provider=FakeProvider(fail_times=99), cache=cache)
    second = gw2.complete(req(), sess2, HUMAN)
    assert prov2.calls == [] and second.cache_hit and second.cost_usd == 0.0
    assert second.output == first.output


def test_replay_miss_raises_instead_of_calling_the_network():
    cache = RecordReplayCache("replay")
    gw, prov, _, sess = build(cache=cache)
    with pytest.raises(ReplayMiss):
        gw.complete(req(), sess, HUMAN)
    assert prov.calls == []


def test_cache_persists_to_disk(tmp_path):
    path = tmp_path / "cache.json"
    cache = RecordReplayCache("record", path)
    gw, _, _, sess = build(cache=cache)
    gw.complete(req(), sess, HUMAN)
    replay = RecordReplayCache("replay", path)
    gw2, prov2, _, sess2 = build(cache=replay)
    assert gw2.complete(req(), sess2, HUMAN).cache_hit and prov2.calls == []


def test_cache_is_append_only_and_runs_get_their_own_namespace(tmp_path):
    from ednet.gateway import cache_namespace

    path = tmp_path / "llm_cache.json"
    rec = RecordReplayCache("record", path)
    req = LLMRequest("openai:gpt-6-luna", "sys", "user", max_tokens=10)
    rec.put(req, LLMResponse("run0", 1, 1))
    with cache_namespace("run1"):
        assert rec.get(req) is None  # a repeated run is a new sample, not a replay of run 0
        rec.put(req, LLMResponse("run1", 1, 1))
    assert rec.get(req).text == "run0"
    assert not path.exists() and len(path.with_suffix(".jsonl").read_text().splitlines()) == 2
    with path.with_suffix(".jsonl").open("a") as fh:
        fh.write('{"k": "cut')  # a line cut by a crash is ignored
    again = RecordReplayCache("replay", path)
    with cache_namespace("run1"):
        assert again.get(req).text == "run1"
