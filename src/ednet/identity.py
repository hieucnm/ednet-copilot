"""Principals and roles. Roles are checked in backend code, never trusted from a client."""

from __future__ import annotations

from dataclasses import dataclass

ROLE_AGENT = "agent"
ROLE_SYSTEM = "system"
ROLE_NETWORK_ADMIN = "network_admin"
ROLE_COORDINATOR = "coordinator"
ROLE_REVIEWER = "reviewer"
ROLE_VIEWER = "viewer"

REVIEW_ROLES = frozenset({ROLE_REVIEWER, ROLE_NETWORK_ADMIN})
RELEASE_ROLES = frozenset({ROLE_NETWORK_ADMIN, ROLE_COORDINATOR, ROLE_REVIEWER})


@dataclass(frozen=True)
class Principal:
    user_id: str
    role: str
    institution: str | None = None  # tenant for scope filtering (None = no institution-internal access)

    @property
    def is_agent(self) -> bool:
        return self.role == ROLE_AGENT

    @property
    def is_system(self) -> bool:
        return self.role == ROLE_SYSTEM
