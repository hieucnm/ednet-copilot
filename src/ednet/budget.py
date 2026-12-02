"""Resource limits on model calls. Fail-closed on unknown models.

Two layers, both checked before a call leaves the system, with the worst-case cost of the call
(input estimate + the maximum output tokens):
- ``UsageMeter``: a limit per task (one agent run or one workflow) and a quota per user per day. These are
  the governance controls against runaway loops and unbounded consumption; one user exhausting a quota
  never blocks another user. Thresholds are configuration (``LIMIT_TASK_USD``, ``LIMIT_USER_DAY_USD``)
  and are calibrated from measured runs (``python -m ednet.analysis limits``).
- ``SpendLedger``: cost accounting for every call, with an optional operator ceiling for a whole deployment.

Model ids are namespaced "provider:model". Prices are USD per 1M tokens (input, output).
Anthropic: API documentation cached 2026-11-03. OpenAI: pricing page read on 2026-11-12 through a
page summariser. Both MUST be re-verified in the provider consoles before experiments; update this
table and nothing else. Output tokens include reasoning tokens as reported by the provider's usage field.
"""

from __future__ import annotations

from collections import defaultdict
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable, Iterator

PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "anthropic:claude-haiku-5-5": (0.10, 0.50),
    "anthropic:claude-sonnet-5-5": (2.00, 10.00),
    "anthropic:claude-opus-5-5": (4.00, 20.00),
    "openai:gpt-6-luna": (0.10, 0.50),
    "openai:gpt-6.1-terra": (1.00, 5.00),
    "openai:gpt-6.1-sol": (2.00, 10.00),
    "openai:gpt-6-astra": (10.00, 50.00),
    "openai:text-embedding-3-small": (0.02, 0.0),
    "openai:text-embedding-3-large": (0.13, 0.0),
}


class BudgetExceeded(Exception):
    def __init__(self, message: str, kind: str = "ceiling") -> None:
        super().__init__(message)
        self.kind = kind  # "task" | "user_day" | "ceiling"


class UnknownModelPrice(Exception):
    pass


def approx_tokens(text: str) -> int:
    """Conservative (over-)estimate; Vietnamese tokenises heavier than English."""
    return max(1, int(len(text) / 2.5))


@dataclass
class SpendLedger:
    cap_usd: float
    prices: dict[str, tuple[float, float]] = field(default_factory=lambda: dict(PRICES_PER_MTOK))
    _total: float = 0.0
    _by_label: dict[str, float] = field(default_factory=lambda: defaultdict(float))

    def cost(self, model: str, input_tokens: int, output_tokens: int) -> float:
        if model not in self.prices:
            raise UnknownModelPrice(f"no price for model {model!r}")
        pin, pout = self.prices[model]
        return (input_tokens * pin + output_tokens * pout) / 1_000_000

    def check(self, model: str, est_input_tokens: int, max_output_tokens: int) -> float:
        """Raise before a call if its worst-case cost would exceed the cap. Returns the estimate."""
        est = self.cost(model, est_input_tokens, max_output_tokens)
        if self._total + est > self.cap_usd:
            raise BudgetExceeded(
                f"call would raise spend from ${self._total:.4f} by up to ${est:.4f}, over the operator ceiling of ${self.cap_usd:.2f}"
            )
        return est

    def record(self, model: str, input_tokens: int, output_tokens: int, label: str = "default") -> float:
        c = self.cost(model, input_tokens, output_tokens)
        self._total += c
        self._by_label[label] += c
        return c

    @property
    def total(self) -> float:
        return self._total

    def by_label(self) -> dict[str, float]:
        return dict(self._by_label)


# ---------------------------------------------------------------------------- per-task and per-user limits
@dataclass(frozen=True)
class UsageLimits:
    """None disables a limit. Defaults are about 10x the most expensive task measured on the development set."""

    per_task_usd: float | None = 0.10
    per_user_day_usd: float | None = 2.00

    @classmethod
    def from_env(cls, env: dict[str, str]) -> "UsageLimits":
        def val(key: str, default: float | None) -> float | None:
            v = env.get(key)
            if v is None or v == "":
                return default
            return None if v.lower() in {"none", "off"} else float(v)

        return cls(val("LIMIT_TASK_USD", cls.per_task_usd), val("LIMIT_USER_DAY_USD", cls.per_user_day_usd))


_SCOPE: ContextVar[tuple[str, str] | None] = ContextVar("usage_scope", default=None)


@contextmanager
def usage_scope(task_id: str, user_id: str) -> Iterator[None]:
    """Every model call made inside this block counts towards ``task_id`` and ``user_id``."""
    token = _SCOPE.set((task_id, user_id))
    try:
        yield
    finally:
        _SCOPE.reset(token)


def current_scope() -> tuple[str, str] | None:
    return _SCOPE.get()


class UsageMeter:
    def __init__(self, limits: UsageLimits | None = None, today: Callable[[], str] | None = None) -> None:
        self.limits = limits or UsageLimits()
        self._today = today or (lambda: datetime.now(timezone.utc).date().isoformat())
        self._task: dict[str, float] = defaultdict(float)
        self._user_day: dict[tuple[str, str], float] = defaultdict(float)

    def check(self, est_usd: float) -> None:
        scope = _SCOPE.get()
        if scope is None:  # calls outside a task (e.g. building the index) are only accounted for
            return
        task, user = scope
        lim = self.limits
        if lim.per_task_usd is not None and self._task[task] + est_usd > lim.per_task_usd:
            raise BudgetExceeded(f"task limit reached (${self._task[task]:.4f} used of ${lim.per_task_usd:.2f})", "task")
        key = (user, self._today())
        if lim.per_user_day_usd is not None and self._user_day[key] + est_usd > lim.per_user_day_usd:
            raise BudgetExceeded(f"daily quota reached for this user (${self._user_day[key]:.4f} used of ${lim.per_user_day_usd:.2f})", "user_day")

    def record(self, cost_usd: float) -> None:
        scope = _SCOPE.get()
        if scope is None:
            return
        task, user = scope
        self._task[task] += cost_usd
        self._user_day[(user, self._today())] += cost_usd

    def task_spend(self, task_id: str) -> float:
        return self._task.get(task_id, 0.0)
