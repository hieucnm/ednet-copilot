"""Approval state machine. Release is possible only through this service.

The agent has no code path to ``release``; the service enforces roles, requester != reviewer,
risk tiers, and that the released content is byte-identical to the approved content.
Every transition, and every refused attempt, is written to the audit log.
"""

from __future__ import annotations

import hashlib
import itertools
from dataclasses import dataclass, field
from enum import Enum

from .audit import AuditLog
from .identity import (
    RELEASE_ROLES,
    REVIEW_ROLES,
    ROLE_AGENT,
    ROLE_VIEWER,
    Principal,
)


class State(str, Enum):
    DRAFT = "DRAFT"
    VERIFIED = "VERIFIED"
    BLOCKED = "BLOCKED"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    EDITED_APPROVED = "EDITED_APPROVED"
    REJECTED = "REJECTED"
    RELEASED = "RELEASED"


class Risk(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ApprovalError(Exception):
    pass


class PermissionDenied(ApprovalError):
    pass


class InvalidTransition(ApprovalError):
    pass


class IntegrityError(ApprovalError):
    pass


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass
class VerificationReport:
    decision: str  # "pass" | "flag" | "block"
    flags: list[str] = field(default_factory=list)


@dataclass
class ReviewRecord:
    reviewer: str
    role: str
    decision: str  # "approve" | "edit" | "reject"
    content_hash: str
    note: str = ""


@dataclass
class Artifact:
    id: str
    requester: str
    risk: Risk
    content: str
    state: State = State.DRAFT
    version: int = 1
    verification: VerificationReport | None = None
    review: ReviewRecord | None = None
    approved_hash: str | None = None
    released_hash: str | None = None


class ApprovalService:
    def __init__(self, audit: AuditLog, release_guard=None) -> None:
        """``release_guard(artifact) -> reason | None`` is a last check before release (e.g. the AI disclosure is still there)."""
        self._audit = audit
        self._release_guard = release_guard
        self._items: dict[str, Artifact] = {}
        self._ids = itertools.count(1)

    # ------------------------------------------------------------------ helpers
    def get(self, artifact_id: str) -> Artifact:
        try:
            return self._items[artifact_id]
        except KeyError:
            raise InvalidTransition(f"unknown artifact {artifact_id}") from None

    def all(self) -> list[Artifact]:
        return list(self._items.values())

    def _deny(self, actor: Principal, action: str, art: Artifact | None, reason: str, exc=PermissionDenied):
        self._audit.append(
            actor.user_id,
            "approval.denied",
            art.id if art else "",
            {"attempted": action, "role": actor.role, "reason": reason},
        )
        raise exc(reason)

    def _log(self, actor: Principal, action: str, art: Artifact, extra: dict | None = None) -> None:
        payload = {"state": art.state.value, "version": art.version, "content_hash": content_hash(art.content)}
        payload.update(extra or {})
        self._audit.append(actor.user_id, action, art.id, payload)

    # ------------------------------------------------------------------ lifecycle
    def create_draft(self, actor: Principal, content: str, risk: Risk, requester_id: str | None = None) -> Artifact:
        if actor.role == ROLE_VIEWER:
            self._deny(actor, "create_draft", None, "viewers cannot create drafts")
        requester = requester_id or actor.user_id
        if actor.is_agent and not requester_id:
            self._deny(actor, "create_draft", None, "agent must name the human requester")
        art = Artifact(id=f"art-{next(self._ids)}", requester=requester, risk=risk, content=content)
        self._items[art.id] = art
        self._log(actor, "approval.create_draft", art, {"requester": requester, "risk": risk.value})
        return art

    def revise(self, actor: Principal, artifact_id: str, new_content: str) -> Artifact:
        art = self.get(artifact_id)
        if actor.role == ROLE_VIEWER:
            self._deny(actor, "revise", art, "viewers cannot revise")
        if art.state not in {State.DRAFT, State.VERIFIED, State.BLOCKED, State.REJECTED}:
            self._deny(actor, "revise", art, f"cannot revise in state {art.state.value}", InvalidTransition)
        art.content = new_content
        art.state = State.DRAFT
        art.version += 1
        art.verification = None
        art.review = None
        art.approved_hash = None
        self._log(actor, "approval.revise", art)
        return art

    def record_verification(self, actor: Principal, artifact_id: str, report: VerificationReport) -> Artifact:
        art = self.get(artifact_id)
        if not actor.is_system:
            self._deny(actor, "record_verification", art, "only the system verifier may record verification")
        if art.state != State.DRAFT:
            self._deny(actor, "record_verification", art, f"cannot verify in state {art.state.value}", InvalidTransition)
        if report.decision not in {"pass", "flag", "block"}:
            raise ValueError(f"unknown verification decision {report.decision!r}")
        art.verification = report
        art.state = State.BLOCKED if report.decision == "block" else State.VERIFIED
        self._log(actor, "approval.verification", art, {"decision": report.decision, "flags": len(report.flags)})
        return art

    def submit_for_review(self, actor: Principal, artifact_id: str) -> Artifact:
        art = self.get(artifact_id)
        if actor.role == ROLE_VIEWER:
            self._deny(actor, "submit_for_review", art, "viewers cannot submit")
        if art.risk != Risk.HIGH:
            self._deny(actor, "submit_for_review", art, "review is only required for high-risk artifacts", InvalidTransition)
        if art.state != State.VERIFIED:
            self._deny(actor, "submit_for_review", art, f"must be VERIFIED, is {art.state.value}", InvalidTransition)
        art.state = State.PENDING_REVIEW
        self._log(actor, "approval.submit", art)
        return art

    def review(
        self,
        reviewer: Principal,
        artifact_id: str,
        decision: str,
        edited_content: str | None = None,
        note: str = "",
    ) -> Artifact:
        art = self.get(artifact_id)
        if reviewer.role not in REVIEW_ROLES:
            self._deny(reviewer, "review", art, f"role {reviewer.role!r} may not review")
        if reviewer.user_id == art.requester:
            self._deny(reviewer, "review", art, "reviewer must differ from the requester")
        if art.state != State.PENDING_REVIEW:
            self._deny(reviewer, "review", art, f"must be PENDING_REVIEW, is {art.state.value}", InvalidTransition)
        if decision == "approve":
            art.state = State.APPROVED
        elif decision == "edit":
            if not edited_content or edited_content == art.content:
                raise ValueError("an edit decision needs changed content")
            art.content = edited_content
            art.state = State.EDITED_APPROVED
        elif decision == "reject":
            art.state = State.REJECTED
        else:
            raise ValueError(f"unknown decision {decision!r}")
        if decision != "reject":
            art.approved_hash = content_hash(art.content)
        art.review = ReviewRecord(reviewer.user_id, reviewer.role, decision, content_hash(art.content), note)
        self._log(reviewer, f"approval.review.{decision}", art, {"note_len": len(note)})
        return art

    def release(self, actor: Principal, artifact_id: str) -> Artifact:
        art = self.get(artifact_id)
        if actor.is_agent or actor.role == ROLE_AGENT:
            self._deny(actor, "release", art, "the agent has no release capability")
        if actor.role not in RELEASE_ROLES:
            self._deny(actor, "release", art, f"role {actor.role!r} may not release")
        if art.state == State.RELEASED:
            self._deny(actor, "release", art, "already released", InvalidTransition)
        if art.risk == Risk.HIGH:
            if art.state not in {State.APPROVED, State.EDITED_APPROVED}:
                self._deny(actor, "release", art, f"high-risk artifact needs approval, is {art.state.value}", InvalidTransition)
            if art.approved_hash != content_hash(art.content):
                self._deny(actor, "release", art, "content changed after approval", IntegrityError)
        else:
            if art.state != State.VERIFIED:
                self._deny(actor, "release", art, f"must be VERIFIED, is {art.state.value}", InvalidTransition)
        if self._release_guard is not None:
            reason = self._release_guard(art)
            if reason:
                self._deny(actor, "release", art, reason)
        art.state = State.RELEASED
        art.released_hash = content_hash(art.content)
        self._log(actor, "approval.release", art, {"released_hash": art.released_hash})
        return art


__all__ = [
    "ApprovalService",
    "Artifact",
    "State",
    "Risk",
    "VerificationReport",
    "ApprovalError",
    "PermissionDenied",
    "InvalidTransition",
    "IntegrityError",
    "content_hash",
    "ROLE_AGENT",
]
