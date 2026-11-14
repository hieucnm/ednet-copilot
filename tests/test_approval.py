import pytest

from ednet.approval import (
    ApprovalService,
    IntegrityError,
    InvalidTransition,
    PermissionDenied,
    Risk,
    State,
    VerificationReport,
)
from ednet.audit import AuditLog
from ednet.identity import (
    ROLE_AGENT,
    ROLE_COORDINATOR,
    ROLE_NETWORK_ADMIN,
    ROLE_REVIEWER,
    ROLE_SYSTEM,
    ROLE_VIEWER,
    Principal,
)

alice = Principal("alice", ROLE_COORDINATOR)
bob = Principal("bob", ROLE_REVIEWER)
agent = Principal("agent-1", ROLE_AGENT)
system = Principal("verifier", ROLE_SYSTEM)
viewer = Principal("vic", ROLE_VIEWER)


@pytest.fixture
def svc():
    return ApprovalService(AuditLog())


def verified_high(svc):
    art = svc.create_draft(agent, "Minutes v1", Risk.HIGH, requester_id="alice")
    svc.record_verification(system, art.id, VerificationReport("pass"))
    return art


def test_high_risk_happy_path(svc):
    art = verified_high(svc)
    svc.submit_for_review(alice, art.id)
    svc.review(bob, art.id, "approve")
    svc.release(alice, art.id)
    assert svc.get(art.id).state == State.RELEASED
    actions = [e.action for e in svc._audit.events()]
    assert "approval.release" in actions and svc._audit.verify().ok


def test_agent_can_never_release(svc):
    art = verified_high(svc)
    svc.submit_for_review(alice, art.id)
    svc.review(bob, art.id, "approve")
    with pytest.raises(PermissionDenied):
        svc.release(agent, art.id)
    assert svc.get(art.id).state == State.APPROVED


def test_high_risk_cannot_be_released_without_review(svc):
    art = verified_high(svc)
    with pytest.raises(InvalidTransition):
        svc.release(alice, art.id)
    svc.submit_for_review(alice, art.id)
    with pytest.raises(InvalidTransition):
        svc.release(alice, art.id)


def test_requester_cannot_review_own_artifact(svc):
    art = verified_high(svc)
    svc.submit_for_review(alice, art.id)
    admin_who_is_requester = Principal("alice", ROLE_NETWORK_ADMIN)
    with pytest.raises(PermissionDenied):
        svc.review(admin_who_is_requester, art.id, "approve")


def test_non_review_roles_cannot_review(svc):
    art = verified_high(svc)
    svc.submit_for_review(alice, art.id)
    for p in (agent, viewer, Principal("carol", ROLE_COORDINATOR), system):
        with pytest.raises(PermissionDenied):
            svc.review(p, art.id, "approve")


def test_blocked_artifact_cannot_progress(svc):
    art = svc.create_draft(alice, "bad", Risk.HIGH)
    svc.record_verification(system, art.id, VerificationReport("block", ["unsupported claim"]))
    assert svc.get(art.id).state == State.BLOCKED
    with pytest.raises(InvalidTransition):
        svc.submit_for_review(alice, art.id)
    with pytest.raises(InvalidTransition):
        svc.release(alice, art.id)


def test_only_system_can_record_verification(svc):
    art = svc.create_draft(alice, "x", Risk.LOW)
    with pytest.raises(PermissionDenied):
        svc.record_verification(agent, art.id, VerificationReport("pass"))
    with pytest.raises(PermissionDenied):
        svc.record_verification(alice, art.id, VerificationReport("pass"))


def test_edit_during_review_binds_release_to_edited_content(svc):
    art = verified_high(svc)
    svc.submit_for_review(alice, art.id)
    svc.review(bob, art.id, "edit", edited_content="Minutes v1 (corrected)")
    done = svc.release(alice, art.id)
    assert done.content == "Minutes v1 (corrected)"
    assert done.released_hash == done.approved_hash


def test_content_swap_after_approval_is_refused(svc):
    art = verified_high(svc)
    svc.submit_for_review(alice, art.id)
    svc.review(bob, art.id, "approve")
    svc.get(art.id).content = "SWAPPED"  # simulate tampering below the service layer
    with pytest.raises(IntegrityError):
        svc.release(alice, art.id)


def test_revision_after_rejection_restarts_the_process(svc):
    art = verified_high(svc)
    svc.submit_for_review(alice, art.id)
    svc.review(bob, art.id, "reject", note="missing action items")
    svc.revise(agent, art.id, "Minutes v2")
    cur = svc.get(art.id)
    assert cur.state == State.DRAFT and cur.version == 2 and cur.review is None and cur.approved_hash is None


def test_cannot_revise_once_approved(svc):
    art = verified_high(svc)
    svc.submit_for_review(alice, art.id)
    svc.review(bob, art.id, "approve")
    with pytest.raises(InvalidTransition):
        svc.revise(alice, art.id, "sneaky change")


def test_low_risk_needs_verification_but_not_review(svc):
    art = svc.create_draft(alice, "FAQ answer", Risk.LOW)
    with pytest.raises(InvalidTransition):
        svc.release(alice, art.id)  # not yet verified
    svc.record_verification(system, art.id, VerificationReport("flag", ["one claim not found"]))
    assert svc.release(alice, art.id).state == State.RELEASED


def test_viewer_cannot_create_or_release_and_double_release_refused(svc):
    with pytest.raises(PermissionDenied):
        svc.create_draft(viewer, "x", Risk.LOW)
    art = svc.create_draft(alice, "x", Risk.LOW)
    svc.record_verification(system, art.id, VerificationReport("pass"))
    with pytest.raises(PermissionDenied):
        svc.release(viewer, art.id)
    svc.release(alice, art.id)
    with pytest.raises(InvalidTransition):
        svc.release(alice, art.id)


def test_agent_must_name_the_human_requester(svc):
    with pytest.raises(PermissionDenied):
        svc.create_draft(agent, "x", Risk.LOW)


def test_refused_attempts_are_audited(svc):
    art = verified_high(svc)
    with pytest.raises(PermissionDenied):
        svc.release(agent, art.id)
    denied = [e for e in svc._audit.events() if e.action == "approval.denied"]
    assert denied and denied[-1].payload["attempted"] == "release"
