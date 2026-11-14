"""Spend ledger with a hard cap. Fail-closed on unknown models.

Model ids are namespaced "provider:model". Prices are USD per 1M tokens (input, output).
Anthropic: API documentation cached 2026-11-03. OpenAI: pricing page read on 2026-11-12 through a
page summariser. Both MUST be re-verified in the provider consoles before experiments; update this
table and nothing else. Output tokens include reasoning tokens as reported by the provider's usage field.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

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
    pass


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
                f"call would raise spend from ${self._total:.4f} by up to ${est:.4f}, over the ${self.cap_usd:.2f} cap"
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
