"""Model roles: which provider/model plays the agent, the judge, and the embedder.

Swapping roles (e.g. OpenAI as agent and Anthropic as judge, or the reverse) is configuration only:

    MODEL_AGENT=openai:gpt-6-luna          MODEL_JUDGE=anthropic:claude-haiku-5-5
    MODEL_AGENT=anthropic:claude-sonnet-5-5@high   MODEL_JUDGE=openai:gpt-6.1-sol

Spec syntax: ``provider:model`` with an optional ``@effort`` suffix.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping

from .gateway import LLMRequest

PROVIDERS = frozenset({"openai", "anthropic"})
EFFORTS = frozenset({"none", "low", "medium", "high", "xhigh", "max"})

DEFAULT_ROLES = {
    "agent": "openai:gpt-6-luna",
    "judge": "anthropic:claude-haiku-5-5",
    "embed": "openai:text-embedding-3-small",
}


@dataclass(frozen=True)
class ModelSpec:
    provider: str
    model: str
    effort: str | None = None

    @property
    def id(self) -> str:
        return f"{self.provider}:{self.model}"

    def request(self, system: str, user: str, max_tokens: int = 1024, label: str = "default") -> LLMRequest:
        return LLMRequest(self.id, system, user, max_tokens=max_tokens, label=label, effort=self.effort)


def parse_spec(spec: str) -> ModelSpec:
    spec = spec.strip()
    effort = None
    if "@" in spec:
        spec, _, effort = spec.rpartition("@")
        if effort not in EFFORTS:
            raise ValueError(f"unknown effort {effort!r}; expected one of {sorted(EFFORTS)}")
    provider, sep, model = spec.partition(":")
    if not sep or not model or provider not in PROVIDERS:
        raise ValueError(f"bad model spec {spec!r}; expected '<{'|'.join(sorted(PROVIDERS))}>:<model>[@effort]'")
    return ModelSpec(provider, model, effort)


@dataclass(frozen=True)
class ModelRoles:
    agent: ModelSpec
    judge: ModelSpec
    embed: ModelSpec

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "ModelRoles":
        def pick(role: str) -> ModelSpec:
            return parse_spec(env.get(f"MODEL_{role.upper()}") or DEFAULT_ROLES[role])

        return cls(agent=pick("agent"), judge=pick("judge"), embed=pick("embed"))
