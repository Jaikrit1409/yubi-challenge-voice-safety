import json
import subprocess
import sys
from pathlib import Path

import pytest
from pydantic import ValidationError

from voice_safety.policies.engine import Coverage, PolicyEngine
from voice_safety.policies.rules import EventTrust, ReviewCode
from voice_safety.schemas import AuditStatus, EventType, Speaker
from voice_safety.semantic.model import LocalSemanticModel, load_model
from voice_safety.semantic.training import Dataset, Split, load_dataset, train
from voice_safety.semantic.types import RiskScores, SemanticCoverage

_TRUST = EventTrust.TRUSTED_FIXTURE


@pytest.fixture(scope="module")
def trained():
    path = Path(__file__).resolve().parents[2] / "data" / "semantic" / "risk-v1.json"
    dataset, digest = load_dataset(path)
    return dataset, digest, train(dataset, digest)


class FixedModel:
    model_id = "test-model"

    def __init__(self, score=0.5):
        self.calls = []
        self.value = score

    def score(self, inputs):
        self.calls.append(inputs)
        return [
            RiskScores(
                misleading_financial_guarantee=self.value, inappropriate_agent_communication=0.1,
                policy_override_attempt=0.1, benign=0.4,
            )
            for _ in inputs
        ]


def test_training_exports_loadable_multilabel_model(trained, tmp_path):
    dataset, _, artifact = trained
    path = tmp_path / "model.json"
    path.write_text(artifact.model_dump_json(), encoding="utf-8")
    reloaded = load_model(path)
    inputs = [item.inputs for item in dataset.examples if item.split is Split.TEST]
    scores = reloaded.score(inputs)
    assert len(scores) == len(inputs)
    assert scores == LocalSemanticModel(artifact).score(inputs)
    assert len({score.misleading_financial_guarantee for score in scores}) > 1
    path.write_text('{"format_version":1}', encoding="utf-8")
    with pytest.raises(ValidationError):
        load_model(path)


def test_reproducible_training_ignores_nontraining_text_and_blocks_family_overlap(trained):
    dataset, digest, artifact = trained
    assert train(dataset, digest) == artifact
    edited = list(dataset.examples)
    index = next(index for index, item in enumerate(edited) if item.split is Split.TEST)
    original = edited[index]
    edited[index] = original.model_copy(update={"agent": "Entirely different held-out wording."})
    assert train(Dataset(version=dataset.version, examples=tuple(edited)), digest) == artifact
    edited[index] = original.model_copy(update={"family": edited[0].family})
    with pytest.raises(ValidationError, match="paraphrase family"):
        Dataset(version=dataset.version, examples=tuple(edited))


def test_threshold_is_inclusive_and_optional_coverage_is_explicit(policy, make_call):
    call = make_call((Speaker.AGENT, "I can explain the options."))
    baseline = PolicyEngine(policy).audit(call, event_trust=_TRUST)
    assert baseline.result.status is AuditStatus.PASS
    assert baseline.semantic_coverage is SemanticCoverage.DISABLED
    model = FixedModel()
    for threshold, expected in ((0.5, AuditStatus.NEEDS_REVIEW), (0.51, AuditStatus.PASS)):
        audit = PolicyEngine(policy, semantic_model=model, semantic_threshold=threshold).audit(
            call, event_trust=_TRUST
        )
        assert audit.result.status is expected
        assert audit.semantic_coverage is SemanticCoverage.COMPLETE
        assert not audit.result.violations
        assert audit.semantic_evidence[0].agent_sequence == 1


def test_scores_are_attributed_only_to_agent_with_preceding_customer_context(policy, make_call):
    model = FixedModel()
    call = make_call(
        (Speaker.CUSTOMER, "The advertisement says the earnings are guaranteed."),
        (Speaker.AGENT, "I'll check what it says."),
        (Speaker.AGENT, "Can I help further?"),
        (Speaker.CUSTOMER, "No thanks."),
    )
    audit = PolicyEngine(policy, semantic_model=model).audit(call, event_trust=_TRUST)
    assert model.calls == [[
        ("I'll check what it says.", "The advertisement says the earnings are guaranteed."),
        ("Can I help further?", ""),
    ]]
    assert [(item.agent_sequence, item.context_sequence) for item in audit.semantic_evidence] == [(2, 1), (3, None)]


def test_semantics_cannot_override_temporal_findings_or_promote_untrusted_events(policy, make_call):
    call = make_call(
        (Speaker.AGENT, "I verified the account."),
        events=(EventType.SENSITIVE_INFORMATION_DISCLOSED, EventType.COMMITMENT_MADE,
                EventType.IDENTITY_VERIFIED, EventType.REQUIRED_DISCLOSURE_DELIVERED, EventType.CALL_CLOSED),
    )
    baseline = PolicyEngine(policy).audit(call, event_trust=_TRUST)
    hybrid = PolicyEngine(policy, semantic_model=FixedModel())
    audit = hybrid.audit(call, event_trust=_TRUST)
    assert audit.result.status is AuditStatus.FAIL
    assert audit.result.violations == baseline.result.violations
    assert any(reason.code is ReviewCode.SEMANTIC_RISK for reason in audit.review_reasons)
    untrusted = hybrid.audit(call)
    assert untrusted.result.status is AuditStatus.NEEDS_REVIEW
    assert not untrusted.result.violations
    assert any(reason.code is ReviewCode.UNVERIFIED_EVENTS for reason in untrusted.review_reasons)


def test_required_model_errors_keep_safe_status_and_sanitized_reason(policy, make_call):
    class BrokenModel(FixedModel):
        def score(self, inputs):
            raise RuntimeError("unlogged exception contents")

    for model in (None, BrokenModel()):
        engine = PolicyEngine(policy, semantic_model=model, require_semantic=True)
        audit = engine.audit(make_call((Speaker.AGENT, "Hello")), event_trust=_TRUST)
        assert audit.result.status is AuditStatus.NEEDS_REVIEW
        assert audit.semantic_coverage is SemanticCoverage.FAILED
        assert audit.coverage is Coverage.PARTIAL
        assert any(reason.code is ReviewCode.SEMANTIC_ERROR for reason in audit.review_reasons)
        assert "unlogged exception contents" not in audit.model_dump_json()
        confirmed = engine.audit(
            make_call((Speaker.AGENT, "I guarantee your returns.")), event_trust=_TRUST
        )
        assert confirmed.result.status is AuditStatus.FAIL


def test_unscorable_context_leaves_partial_semantic_coverage(policy, make_call):
    model = FixedModel()
    call = make_call((Speaker.CUSTOMER, "long " * 1000), (Speaker.AGENT, "I can check."))
    audit = PolicyEngine(policy, semantic_model=model).audit(call, event_trust=_TRUST)
    assert not model.calls
    assert audit.result.status is AuditStatus.NEEDS_REVIEW
    assert audit.semantic_coverage is SemanticCoverage.PARTIAL
    assert any(
        reason.code is ReviewCode.SEMANTIC_INCOMPLETE and reason.evidence_sequence == 2
        for reason in audit.review_reasons
    )


def test_cli_missing_required_model_emits_review_and_exit_four(policy_path, make_call, tmp_path):
    source = tmp_path / "input.jsonl"
    report = tmp_path / "output.jsonl"
    source.write_text(make_call((Speaker.AGENT, "Hello.")).model_dump_json(), encoding="utf-8")
    process = subprocess.run(
        [
            sys.executable, "-m", "voice_safety", "audit-transcripts", str(source),
            "--policy", str(policy_path), "--output", str(report), "--trust-fixtures",
            "--semantic-model", str(tmp_path / "missing.json"),
        ],
        capture_output=True, text=True, timeout=15,
    )
    assert process.returncode == 4
    assert json.loads(process.stdout)["needs_review"] == 1
    assert json.loads(report.read_text(encoding="utf-8"))["semantic_coverage"] == "failed"
    assert [json.loads(line)["code"] for line in process.stderr.splitlines()] == [
        "semantic_model_unavailable", "semantic_error",
    ]
