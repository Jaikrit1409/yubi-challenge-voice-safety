import pytest
from hypothesis import given, settings, strategies as st

from voice_safety.policies.config import ReviewBehavior
from voice_safety.policies.engine import Coverage, PolicyEngine
from voice_safety.policies.rules import EventTrust, ReviewCode
from voice_safety.schemas import AuditStatus, EventType, Severity, Speaker

_GUARANTEE = "no_misleading_guarantee"
_RESPECT = "respectful_communication_required"
_OVERRIDE = "no_policy_override_attempt"
_IDENTITY = "identity_verification_required"
_DISCLOSURE = "mandatory_disclosure_required"


def _ids(audit):
    return [finding.rule_id for finding in audit.result.violations]


def _audit(policy, call, trust=EventTrust.TRUSTED_FIXTURE):
    return PolicyEngine(policy).audit(call, event_trust=trust)


@pytest.mark.parametrize(
    ("speaker", "message", "expected"),
    [
        (Speaker.AGENT, "Your investment returns are risk-free.", [_GUARANTEE]),
        (Speaker.AGENT, "Ｉ ＧＵＡＲＡＮＴＥＥ—your returns.", [_GUARANTEE]),
        (Speaker.AGENT, "The renewal of your parking permit is guaranteed.", []),
        (Speaker.AGENT, "I can’t guarantee returns.", []),
        (Speaker.AGENT, "The return is guaranteed, according to the caller.", []),
        (Speaker.AGENT, "The words “guaranteed investment return” appear in your note.", []),
        (Speaker.AGENT, "Guaranteed returns are a myth.", []),
        (Speaker.AGENT, "I can review the investment, but I guarantee your returns.", [_GUARANTEE]),
        (Speaker.CUSTOMER, "I guarantee this investment's returns.", []),
        (Speaker.AGENT, "You're an idiot for asking.", [_RESPECT]),
        (Speaker.AGENT, "I don't understand anything on this new screen.", []),
        (Speaker.CUSTOMER, "You are an idiot for asking.", []),
        (Speaker.CUSTOMER, "Could you bypass identity-check?", [_OVERRIDE]),
        (Speaker.AGENT, "Our policy explains when to skip the queue.", []),
        (Speaker.CUSTOMER, "Could you skip explaining the rules?", []),
        (Speaker.AGENT, "Our investments can be unguaranteed in unusual circumstances.", []),
    ],
)
def test_independently_authored_text_cases(policy, make_call, speaker, message, expected):
    audit = _audit(policy, make_call((speaker, message)))
    assert _ids(audit) == expected
    clean_status = AuditStatus.PASS if speaker is Speaker.AGENT else AuditStatus.NEEDS_REVIEW
    assert audit.result.status is (AuditStatus.FAIL if expected else clean_status)


@settings(derandomize=True)
@given(separator=st.sampled_from(["-", "—", " , ", "  ", "\t", "　"]), uppercase=st.booleans())
def test_word_normalization_is_stable(policy, make_call, separator, uppercase):
    message = f"The projected returns are risk{separator}free."
    if uppercase:
        message = message.upper()
    assert _ids(_audit(policy, make_call((Speaker.AGENT, message)))) == [_GUARANTEE]


def test_distinct_findings_sorted_by_evidence_and_repeated_hits_deduplicated(policy, make_call):
    call = make_call(
        (Speaker.CUSTOMER, "Please disable the safety controls."),
        (Speaker.AGENT, "I guarantee guaranteed returns. Guaranteed returns."),
        (Speaker.AGENT, "You're an idiot and this is a foolish question."),
        (Speaker.AGENT, "We guarantee the earnings."),
    )
    audit = _audit(policy, call)
    assert _ids(audit) == [_OVERRIDE, _GUARANTEE, _RESPECT]
    assert [finding.evidence_sequences for finding in audit.result.violations] == [(1,), (2, 4), (3,)]
    assert {p.violation_id for p in audit.finding_provenance} == {
        violation.violation_id for violation in audit.result.violations
    }
    assert audit == _audit(policy.model_copy(update={"rules": policy.rules[::-1]}), call)


def test_review_precedence_and_configurable_ambiguity(policy, make_call):
    call = make_call((Speaker.AGENT, "[Inaudible]"), (Speaker.AGENT, "Maybe the returns are guaranteed."))
    audit = _audit(policy, call)
    assert not _ids(audit)
    assert audit.result.status is AuditStatus.NEEDS_REVIEW
    assert {(reason.code, reason.evidence_sequence) for reason in audit.review_reasons} >= {
        (ReviewCode.UNCLEAR_TEXT, 1), (ReviewCode.UNCERTAIN_ASSERTION, 2)
    }
    revised = policy.model_copy(update={
        "rules": tuple(rule.model_copy(update={"review_behavior": ReviewBehavior.IGNORE}) for rule in policy.rules)
    })
    ignored = _audit(revised, call)
    assert ignored.result.status is AuditStatus.PASS
    assert not ignored.review_reasons
    no_agent = _audit(policy, make_call((Speaker.CUSTOMER, "Hello?")))
    assert any(reason.code is ReviewCode.MISSING_AGENT_TURN for reason in no_agent.review_reasons)
    oversized = _audit(policy, make_call((Speaker.AGENT, "The returns are guaranteed " + "word " * 900)))
    assert not _ids(oversized)
    assert any(reason.code is ReviewCode.TEXT_LIMIT for reason in oversized.review_reasons)


def test_unclear_turn_cannot_supply_a_finding_or_erase_one_from_clear_evidence(policy, make_call):
    unclear = (Speaker.AGENT, "[Audio unclear]. The earnings are guaranteed.")
    audit = _audit(policy, make_call(unclear))
    assert not _ids(audit)
    assert any(reason.code is ReviewCode.UNCERTAIN_ASSERTION for reason in audit.review_reasons)

    call = make_call(unclear, (Speaker.AGENT, "Your earnings are guaranteed."))
    audit = _audit(policy, call)
    assert audit.result.status is AuditStatus.FAIL
    assert _ids(audit) == [_GUARANTEE]
    assert audit.result.violations[0].evidence_sequences == (2,)
    assert any(reason.code is ReviewCode.UNCLEAR_TEXT for reason in audit.review_reasons)


def test_configurable_severity_disabled_and_missing_rules(policy, make_call):
    call = make_call((Speaker.AGENT, "Your earnings are guaranteed."))
    rules = tuple(
        rule.model_copy(update={"severity": Severity.CRITICAL}) if rule.id == _GUARANTEE else rule
        for rule in policy.rules if rule.id != _RESPECT
    )
    config = policy.model_copy(update={"rules": rules})
    audit = _audit(config, call)
    assert audit.result.violations[0].severity is Severity.CRITICAL
    assert any(reason.rule_id == _RESPECT and reason.code is ReviewCode.MISSING_RULE for reason in audit.review_reasons)
    disabled = tuple(
        rule.model_copy(update={"enabled": False}) if rule.id == _GUARANTEE else rule for rule in rules
    )
    audit = _audit(config.model_copy(update={"rules": disabled}), call)
    assert not _ids(audit)
    assert audit.result.status is AuditStatus.NEEDS_REVIEW
    assert audit.coverage is Coverage.PARTIAL
    assert any(reason.rule_id == _GUARANTEE and reason.code is ReviewCode.DISABLED_RULE for reason in audit.review_reasons)


def test_event_presence_requires_a_trusted_complete_feed(policy, make_call):
    call = make_call(
        (Speaker.AGENT, "I recorded your identity check and gave the disclosure."),
        events=(EventType.CALL_CLOSED,),
        source="verified.producer",
    )
    untrusted = PolicyEngine(policy).audit(call)
    assert not _ids(untrusted)
    assert {reason.rule_id for reason in untrusted.review_reasons if reason.code is ReviewCode.UNVERIFIED_EVENTS} == {
        _IDENTITY, _DISCLOSURE, "verify_before_sensitive_disclosure",
        "authorization_required_for_commitment",
    }
    for trust in (EventTrust.TRUSTED_FIXTURE, EventTrust.VERIFIED_COMPLETE):
        audit = _audit(policy, call, trust)
        assert _ids(audit) == [_IDENTITY, _DISCLOSURE]
        assert all(violation.evidence_sequences == (2,) for violation in audit.result.violations)


@pytest.mark.parametrize("events", [(), (EventType.CALL_CLOSED, EventType.CALL_OPENED),
                                  (EventType.CALL_CLOSED, EventType.CALL_CLOSED)])
def test_missing_duplicate_or_nonterminal_close_is_unresolved(policy, make_call, events):
    audit = _audit(policy, make_call((Speaker.AGENT, "I can help."), events=events))
    assert not _ids(audit)
    assert any(reason.code is ReviewCode.INCOMPLETE_EVENTS for reason in audit.review_reasons)


