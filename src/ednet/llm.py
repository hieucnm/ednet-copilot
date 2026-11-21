"""Thin client that keeps everything in the masked (token) space and parses model JSON.

Pipeline code (workflows, verifier, agent) works on masked text end to end: the gateway masks
anything that is still raw, and this client never unmasks. Only the final presentation step
(`unmask_for_display`) turns tokens back into names, and only for a human principal.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Callable
from typing import Any

from .gateway import GatewayResult, LLMGateway, Session
from .identity import Principal
from .models import ModelSpec


class BadModelOutput(Exception):
    pass


def extract_json(text: str) -> Any:
    """First balanced JSON object or array in ``text`` (tolerates code fences and prose)."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S)
    pairs = (("{", "}"), ("[", "]"))
    # try the structure that starts earliest first, so an array of objects is returned whole
    for opener, closer in sorted(pairs, key=lambda p: (t.find(p[0]) if t.find(p[0]) != -1 else len(t) + 1)):
        start = t.find(opener)
        while start != -1:
            depth, in_str, esc = 0, False, False
            for i in range(start, len(t)):
                ch = t[i]
                if in_str:
                    if esc:
                        esc = False
                    elif ch == "\\":
                        esc = True
                    elif ch == '"':
                        in_str = False
                    continue
                if ch == '"':
                    in_str = True
                elif ch == opener:
                    depth += 1
                elif ch == closer:
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(t[start : i + 1])
                        except json.JSONDecodeError:
                            break
            start = t.find(opener, start + 1)
    raise BadModelOutput("no valid JSON in model output")


@dataclass
class CallStats:
    calls: int = 0
    cost_usd: float = 0.0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hits: int = 0


class LLMClient:
    def __init__(self, gateway: LLMGateway, session: Session, actor: Principal, masker=None) -> None:
        self.gateway = gateway
        self.session = session
        self.actor = actor
        self._masker = masker
        self.stats = CallStats()
        self.listeners: list[Callable[[dict], None]] = []  # UI/trace hooks; receive one dict per model call

    def mask(self, text: str) -> str:
        if self._masker is None:
            return text
        return self._masker.mask(text, self.session.vault)

    def unmask_for_display(self, text: str, viewer: Principal) -> str:
        if viewer.is_agent:
            raise PermissionError("agents never receive unmasked text")
        return self.session.vault.unmask(text)

    def complete(self, spec: ModelSpec, system: str, user: str, max_tokens: int = 1024, label: str = "default") -> str:
        t0 = time.time()
        res: GatewayResult = self.gateway.complete(spec.request(system, user, max_tokens, label), self.session, self.actor, unmask=False)
        s = self.stats
        if self.listeners:
            ev = {
                "type": "llm_call", "label": label, "model": spec.id, "cache_hit": res.cache_hit,
                "input_tokens": res.response.input_tokens, "output_tokens": res.response.output_tokens,
                "cost_usd": res.cost_usd, "latency_s": round(time.time() - t0, 3),
                # exactly what was sent out: the masked text (the gateway masks again idempotently)
                "sent_system": self.mask(system)[:6000], "sent_user": self.mask(user)[:12000], "received": res.masked_output[:6000],
                "pii_tokens": self.session.vault.stats(),
            }
            for fn in list(self.listeners):
                fn(ev)
        s.calls += 1
        s.cost_usd += res.cost_usd
        s.input_tokens += res.response.input_tokens
        s.output_tokens += res.response.output_tokens
        s.cache_hits += int(res.cache_hit)
        return res.masked_output

    def complete_json(self, spec: ModelSpec, system: str, user: str, max_tokens: int = 1024, label: str = "default", retries: int = 1) -> Any:
        last: Exception | None = None
        for attempt in range(retries + 1):
            text = self.complete(spec, system, user if attempt == 0 else user + "\n\nReturn ONLY valid JSON.", max_tokens, label)
            try:
                return extract_json(text)
            except BadModelOutput as exc:
                last = exc
        raise BadModelOutput(str(last))
