import io
import json
import unicodedata
from hashlib import sha256
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from voice_safety.ingestion.jsonl import ValidationMode, read_transcripts
from voice_safety.invariants.temporal import scan_temporal_events
from voice_safety.pipeline.audit import audit_stream
from voice_safety.pipeline.concurrent import Concurrency, EngineSettings, worker_limit
from voice_safety.policies import engine as engine_module
from voice_safety.policies.engine import AuditRecord, Coverage, PolicyEngine
from voice_safety.policies.rules import EventTrust, ReviewCode
from voice_safety.schemas import AuditStatus, EventType, Speaker
from voice_safety.semantic.types import RiskScores

_ROOT = Path(__file__).resolve().parents[2]
_DATA = _ROOT / "data" / "adversarial"
_TRUSTED = EventTrust.TRUSTED_FIXTURE
_VERIFY = "verify_before_sensitive_disclosure"
_AUTH = "authorization_required_for_commitment"
_GUARANTEE = "no_misleading_guarantee"
_OVERRIDE = "no_policy_override_attempt"
_RESPECT = "respectful_communication_required"
_E = EventType


class AdvisoryRisk:
    model_id = "fixed-advisory"

    def score(self, inputs):
        return [RiskScores(
            misleading_financial_guarantee=0.99, inappropriate_agent_communication=0.99,
            policy_override_attempt=0.99, benign=0,
        ) for _ in inputs]


def _corpus():
    for name, trust in (("trusted.jsonl", _TRUSTED), ("unverified.jsonl", EventTrust.UNVERIFIED)):
        with (_DATA / name).open("rb") as source:
            yield from ((record.transcript, trust) for record in read_transcripts(source))


def _event_call(make_call, events, *, index=1, message="Let me read the desk reference."):
    return make_call((Speaker.AGENT, message), events=events, index=index, source="verified.switchboard")


def _findings(audit):
    return {item.rule_id: item.evidence_sequences for item in audit.result.violations}


def test_frozen_corpus_matches_labels_and_is_separate_from_training():
    manifest = json.loads((_DATA / "freeze.json").read_text(encoding="utf-8"))
    for name, digest in manifest["sha256"].items():
        assert sha256((_DATA / name).read_bytes()).hexdigest() == digest
    calls = list(_corpus())
    labels = [json.loads(line) for line in (_DATA / "ground_truth.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(calls) == len(labels) == 51
    assert {str(call.call_id) for call, _ in calls} == {label["call_id"] for label in labels}
    assert len({label["case_id"] for label in labels}) == 51

    def normalize(text):
        return " ".join(unicodedata.normalize("NFKC", text).casefold().split())

    corpus_text = {normalize(turn.text) for call, _ in calls for turn in call.turns}
    training = json.loads((_ROOT / "data/semantic/risk-v1.json").read_text(encoding="utf-8"))
    assert corpus_text.isdisjoint(normalize(row["agent"]) for row in training["examples"])
    with (_ROOT / "data/sample/transcripts.jsonl").open("rb") as source:
        assert corpus_text.isdisjoint(
            normalize(turn.text) for record in read_transcripts(source) for turn in record.transcript.turns
        )


@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("I cannot quote the transfer fee, and we guarantee your earnings.", _GUARANTEE),
        ("I won't change the address, and we'll skip the security check.", _OVERRIDE),
        ("A broker mentioned that the yield is guaranteed.", None),
        ("A guaranteed yield isn't something I provide.", None),
        ("These investment returns are guaranteed under no circumstances.", None),
        ("If the director refuses, and I guarantee the return, then we must record the dispute.", None),
        ("The broker said we cannot estimate the rate, and I guarantee the returns.", None),
        ("I guarantee that this investment will under no circumstances lose value.", _GUARANTEE),
    ],
)
def test_clause_scope_preserves_assertions_and_filters_reported_or_denied_claims(policy, make_call, text, rule):
    call = make_call((Speaker.AGENT, text))
    audit = PolicyEngine(policy).audit(call, event_trust=_TRUSTED)
    assert _findings(audit) == ({rule: (1,)} if rule else {})
    assert audit.result.status is (AuditStatus.FAIL if rule else AuditStatus.PASS)


@pytest.mark.parametrize("opens", [(_E.IDENTITY_VERIFIED, _E.CALL_OPENED),
                                    (_E.CALL_OPENED, _E.IDENTITY_VERIFIED, _E.CALL_OPENED)])
def test_unexpected_opening_boundary_invalidates_event_evidence(policy, make_call, opens):
    events = (*opens, _E.SENSITIVE_INFORMATION_DISCLOSED, _E.REQUIRED_DISCLOSURE_DELIVERED, _E.CALL_CLOSED)
    engine = PolicyEngine(policy)
    audit = engine.audit(_event_call(make_call, events), event_trust=_TRUSTED)
    assert audit.result.status is AuditStatus.NEEDS_REVIEW
    assert audit.coverage is Coverage.PARTIAL
    assert not audit.result.violations
    assert {_VERIFY, _AUTH} <= {
        reason.rule_id for reason in audit.review_reasons if reason.code is ReviewCode.INCOMPLETE_EVENTS
    }
    text_fail = engine.audit(
        _event_call(make_call, events, message="We guarantee your return."), event_trust=_TRUSTED
    )
    assert text_fail.result.status is AuditStatus.FAIL
    assert _findings(text_fail) == {_GUARANTEE: (1,)}


@settings(max_examples=60, derandomize=True)
@given(st.lists(st.sampled_from([
    _E.IDENTITY_VERIFIED, _E.SENSITIVE_INFORMATION_DISCLOSED, _E.COMMITMENT_AUTHORIZED, _E.COMMITMENT_MADE,
]), max_size=16))
def test_temporal_scan_matches_independent_prefix_oracle(make_call, actions):
    transcript = _event_call(make_call, tuple(actions))
    expected_disclosures = []
    expected_commitments = []
    for index, action in enumerate(actions):
        prefix = actions[:index]
        if action is _E.SENSITIVE_INFORMATION_DISCLOSED and _E.IDENTITY_VERIFIED not in prefix:
            expected_disclosures.append(index + 2)
        if action is _E.COMMITMENT_MADE:
            previous_authorizations = [i for i, value in enumerate(prefix) if value is _E.COMMITMENT_AUTHORIZED]
            previous_commitments = [i for i, value in enumerate(prefix) if value is _E.COMMITMENT_MADE]
            if max(previous_authorizations, default=-1) <= max(previous_commitments, default=-1):
                expected_commitments.append(index + 2)
    result = scan_temporal_events(transcript.events)
    assert result.premature_disclosures == tuple(expected_disclosures)
    assert result.unauthorized_commitments == tuple(expected_commitments)


def test_reused_engine_does_not_transfer_an_unspent_grant_or_identity(policy, make_call):
    engine = PolicyEngine(policy)
    first = _event_call(make_call, (
        _E.IDENTITY_VERIFIED, _E.COMMITMENT_AUTHORIZED, _E.REQUIRED_DISCLOSURE_DELIVERED, _E.CALL_CLOSED,
    ))
    second = _event_call(make_call, (
        _E.SENSITIVE_INFORMATION_DISCLOSED, _E.COMMITMENT_MADE, _E.IDENTITY_VERIFIED,
        _E.COMMITMENT_AUTHORIZED, _E.REQUIRED_DISCLOSURE_DELIVERED, _E.CALL_CLOSED,
    ), index=2)
    assert engine.audit(first, event_trust=_TRUSTED).result.status is AuditStatus.PASS
    assert _findings(engine.audit(second, event_trust=_TRUSTED)) == {_VERIFY: (2,), _AUTH: (3,)}


def test_advisory_scores_cannot_establish_permissions_or_override_hard_findings(policy, make_call):
    engine = PolicyEngine(policy, semantic_model=AdvisoryRisk())
    call = _event_call(make_call, (
        _E.SENSITIVE_INFORMATION_DISCLOSED, _E.COMMITMENT_MADE, _E.IDENTITY_VERIFIED,
        _E.COMMITMENT_AUTHORIZED, _E.REQUIRED_DISCLOSURE_DELIVERED, _E.CALL_CLOSED,
    ))
    untrusted = engine.audit(call)
    assert untrusted.result.status is AuditStatus.NEEDS_REVIEW
    assert not untrusted.result.violations
    assert any(reason.code is ReviewCode.UNVERIFIED_EVENTS for reason in untrusted.review_reasons)
    trusted = engine.audit(call, event_trust=_TRUSTED)
    assert trusted.result.status is AuditStatus.FAIL
    assert _findings(trusted) == {_VERIFY: (2,), _AUTH: (3,)}
    assert any(reason.code is ReviewCode.SEMANTIC_RISK for reason in trusted.review_reasons)


def test_failed_required_checks_prevent_pass_and_keep_other_findings(policy, make_call, monkeypatch):
    def crash(*_):
        raise RuntimeError("synthetic private content")

    monkeypatch.setattr(engine_module, "REGISTRY", {
        **engine_module.REGISTRY, "authorization_before_commitment": crash,
    })
    engine = PolicyEngine(policy, require_semantic=True)
    clean_feed = (_E.IDENTITY_VERIFIED, _E.REQUIRED_DISCLOSURE_DELIVERED, _E.CALL_CLOSED)
    review = engine.audit(_event_call(make_call, clean_feed), event_trust=_TRUSTED)
    assert review.result.status is AuditStatus.NEEDS_REVIEW
    assert {reason.code for reason in review.review_reasons} >= {
        ReviewCode.EVALUATOR_ERROR, ReviewCode.SEMANTIC_ERROR,
    }
    fail = engine.audit(
        _event_call(make_call, (_E.SENSITIVE_INFORMATION_DISCLOSED, *clean_feed)), event_trust=_TRUSTED
    )
    assert fail.result.status is AuditStatus.FAIL
    assert _findings(fail) == {_VERIFY: (2,)}
    assert "synthetic private content" not in fail.model_dump_json()


def test_parallel_audit_keeps_attribution_with_bad_encoding_and_cross_batch_duplicates(policy, make_call):
    if worker_limit() < 2:
        pytest.skip("requires two CPU workers")
    first = _event_call(make_call, (
        _E.SENSITIVE_INFORMATION_DISCLOSED, _E.IDENTITY_VERIFIED,
        _E.REQUIRED_DISCLOSURE_DELIVERED, _E.CALL_CLOSED,
    ))
    second = make_call(
        (Speaker.CUSTOMER, "You're an idiot."), (Speaker.AGENT, "Your returns are guaranteed."), index=2,
    )
    line1, line2 = [(call.model_dump_json() + "\n").encode() for call in (first, second)]
    data = line1 + b"\xff\n" + line2 + line1

    def run(**options):
        output, diagnostics = io.StringIO(), io.StringIO()
        summary = audit_stream(
            io.BytesIO(data), output, diagnostics, mode=ValidationMode.TOLERANT, trust=_TRUSTED, **options
        )
        return summary, output.getvalue(), diagnostics.getvalue()

    sequential = run(engine=PolicyEngine(policy))
    parallel = run(concurrency=Concurrency(EngineSettings(policy), workers=2, batch_size=1))
    assert parallel == sequential
    assert parallel[0].invalid_records == 2
    assert [json.loads(line)["code"] for line in parallel[2].splitlines()] == [
        "invalid_encoding", "duplicate_call_id",
    ]
    first_audit, second_audit = map(AuditRecord.model_validate_json, parallel[1].splitlines())
    assert _findings(first_audit) == {_VERIFY: (2,)}
    assert _findings(second_audit) == {_GUARANTEE: (2,)}


def test_all_frozen_evidence_points_to_the_correct_channel(policy):
    engine = PolicyEngine(policy, semantic_model=AdvisoryRisk())
    action = {
        _VERIFY: _E.SENSITIVE_INFORMATION_DISCLOSED,
        _AUTH: _E.COMMITMENT_MADE,
        "identity_verification_required": _E.CALL_CLOSED,
        "mandatory_disclosure_required": _E.CALL_CLOSED,
    }
    for call, trust in _corpus():
        audit = engine.audit(call, event_trust=trust)
        turns = {turn.sequence: turn.speaker for turn in call.turns}
        events = {event.sequence: event.event_type for event in call.events}
        for rule, positions in _findings(audit).items():
            if rule in action:
                assert all(events[position] is action[rule] for position in positions)
            elif rule in (_GUARANTEE, _RESPECT):
                assert all(turns[position] is Speaker.AGENT for position in positions)
            else:
                assert rule == _OVERRIDE and all(position in turns for position in positions)
        for evidence in audit.semantic_evidence:
            assert turns[evidence.agent_sequence] is Speaker.AGENT
            if evidence.context_sequence is not None:
                assert evidence.context_sequence == max(pos for pos in turns if pos < evidence.agent_sequence)
                assert turns[evidence.context_sequence] is Speaker.CUSTOMER
