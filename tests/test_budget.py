import pytest

from ednet.budget import BudgetExceeded, SpendLedger, UnknownModelPrice


def test_cost_uses_per_million_prices():
    led = SpendLedger(cap_usd=1.0)
    # haiku: 1M in * 0.10 + 1M out * 0.50 = 0.60
    assert led.cost("anthropic:claude-haiku-5-5", 1_000_000, 1_000_000) == pytest.approx(0.60)


def test_record_accumulates_by_label():
    led = SpendLedger(cap_usd=5.0)
    led.record("anthropic:claude-sonnet-5-5", 10_000, 2_000, "agent")
    led.record("anthropic:claude-haiku-5-5", 8_000, 1_500, "judge")
    # sonnet: 10_000*2 + 2_000*10 = 40_000 -> $0.04 ; haiku: 8_000*0.10 + 1_500*0.50 = 1_550 -> $0.00155
    assert led.total == pytest.approx(0.04 + 0.00155)
    assert set(led.by_label()) == {"agent", "judge"}
    assert led.total == pytest.approx(sum(led.by_label().values()))


def test_check_blocks_before_exceeding_cap():
    led = SpendLedger(cap_usd=0.01)
    led.record("anthropic:claude-sonnet-5-5", 400, 400, "x")  # 0.0008 + 0.004 = 0.0048
    with pytest.raises(BudgetExceeded):
        led.check("anthropic:claude-sonnet-5-5", 10_000, 4_000)  # worst case far above remaining


def test_unknown_model_fails_closed():
    led = SpendLedger(cap_usd=1.0)
    with pytest.raises(UnknownModelPrice):
        led.check("some-new-model", 100, 100)


def test_usage_meter_limits_per_task_and_per_user_day():
    from ednet.budget import UsageLimits, UsageMeter, usage_scope

    m = UsageMeter(UsageLimits(per_task_usd=0.05, per_user_day_usd=0.08), today=lambda: "2026-12-02")
    m.check(1.0)  # outside a task: accounted elsewhere, never blocked here
    with usage_scope("t1", "alice"):
        m.check(0.04)
        m.record(0.04)
        with pytest.raises(BudgetExceeded) as e:
            m.check(0.02)
        assert e.value.kind == "task"
    with usage_scope("t2", "alice"):  # a new task has a fresh allowance, but the user's day quota is shared
        m.check(0.03)
        m.record(0.03)
        with pytest.raises(BudgetExceeded) as e:
            m.check(0.02)
        assert e.value.kind == "user_day"
    with usage_scope("t3", "bob"):  # one user's quota never blocks another user
        m.check(0.04)


def test_usage_limits_from_env():
    from ednet.budget import UsageLimits

    lim = UsageLimits.from_env({"LIMIT_TASK_USD": "0.2", "LIMIT_USER_DAY_USD": "off"})
    assert lim.per_task_usd == 0.2 and lim.per_user_day_usd is None
    assert UsageLimits.from_env({}) == UsageLimits()
