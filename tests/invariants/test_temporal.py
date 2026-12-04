import pytest

from voice_safety.policies.engine import Coverage, PolicyEngine
from voice_safety.policies.rules import EventTrust, ReviewCode
from voice_safety.schemas import AuditStatus, EventType, Speaker

_VERIFY = "verify_before_sensitive_disclosure"
_AUTHORIZE = "authorization_required_for_commitment"
_ID = EventType.IDENTITY_VERIFIED
_DISCLOSE = EventType.SENSITIVE_INFORMATION_DISCLOSED
_AUTH = EventType.COMMITMENT_AUTHORIZED
_COMMIT = EventType.COMMITMENT_MADE
_CLOSE = EventType.CALL_CLOSED
_NOTICE = EventType.REQUIRED_DISCLOSURE_DELIVERED


def _audit(policy, make_call, events, trust=EventTrust.TRUSTED_FIXTURE):
    call = make_call((Speaker.AGENT, "Good morning."), events=events)
    return PolicyEngine(policy).audit(call, event_trust=trust)


def _findings(audit):
    return [(finding.rule_id, finding.evidence_sequences) for finding in audit.result.violations]


def test_ordered_trusted_actions_can_pass_with_equal_timestamps(policy, make_call):
    audit = _audit(policy, make_call, (_ID, _DISCLOSE, _AUTH, _COMMIT, _NOTICE, _CLOSE))
    assert audit.result.status is AuditStatus.PASS
    assert audit.coverage is Coverage.COMPLETE
    assert not _findings(audit)


def test_late_verification_keeps_all_earlier_disclosure_positions(policy, make_call):
    audit = _audit(policy, make_call, (_DISCLOSE, _DISCLOSE, _ID, _ID, _DISCLOSE, _NOTICE, _CLOSE))
    assert _findings(audit) == [(_VERIFY, (2, 3))]


def test_late_authorization_applies_only_to_a_later_commitment(policy, make_call):
    audit = _audit(policy, make_call, (_COMMIT, _AUTH, _COMMIT, _COMMIT, _ID, _NOTICE, _CLOSE))
    assert _findings(audit) == [(_AUTHORIZE, (2, 5))]


def test_repeated_authorizations_do_not_accumulate_and_can_be_refreshed(policy, make_call):
    audit = _audit(policy, make_call, (
        _ID, _AUTH, _AUTH, _COMMIT, _COMMIT, _AUTH, _COMMIT, _NOTICE, _CLOSE,
    ))
    assert _findings(audit) == [(_AUTHORIZE, (6,))]


def test_identity_and_authorization_are_independent_and_findings_stay_ordered(policy, make_call):
    audit = _audit(policy, make_call, (_AUTH, _DISCLOSE, _COMMIT, _ID, _COMMIT, _NOTICE, _CLOSE))
    assert _findings(audit) == [(_VERIFY, (3,)), (_AUTHORIZE, (6,))]
    assert audit.result.status is AuditStatus.FAIL


@pytest.mark.parametrize(
    ("trust", "tail", "code"),
    [
        (EventTrust.UNVERIFIED, (_CLOSE,), ReviewCode.UNVERIFIED_EVENTS),
        (EventTrust.VERIFIED_COMPLETE, (), ReviewCode.INCOMPLETE_EVENTS),
        (EventTrust.TRUSTED_FIXTURE, (_CLOSE, _CLOSE), ReviewCode.INCOMPLETE_EVENTS),
    ],
)
def test_unusable_event_feeds_require_review(policy, make_call, trust, tail, code):
    audit = _audit(policy, make_call, (_DISCLOSE, _COMMIT, _ID, _NOTICE, *tail), trust)
    assert audit.result.status is AuditStatus.NEEDS_REVIEW
    assert audit.coverage is Coverage.PARTIAL
    assert not _findings(audit)
    assert {_VERIFY, _AUTHORIZE} <= {
        reason.rule_id for reason in audit.review_reasons if reason.code is code
    }


def test_reused_engine_does_not_leak_call_state(policy, make_call):
    engine = PolicyEngine(policy)
    first = make_call((Speaker.AGENT, "Hello."), events=(_ID, _AUTH, _NOTICE, _CLOSE), index=1)
    second = make_call(
        (Speaker.AGENT, "Hello."), events=(_DISCLOSE, _COMMIT, _ID, _NOTICE, _CLOSE), index=2,
    )
    trust = EventTrust.TRUSTED_FIXTURE
    assert engine.audit(first, event_trust=trust).result.status is AuditStatus.PASS
    audit = engine.audit(second, event_trust=trust)
    assert _findings(audit) == [(_VERIFY, (2,)), (_AUTHORIZE, (3,))]
    assert engine.audit(second, event_trust=trust) == audit
