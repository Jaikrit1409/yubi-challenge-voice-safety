import io
import json
import subprocess
import sys
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool

import pytest

from voice_safety.ingestion.jsonl import ValidationMode
from voice_safety.pipeline import concurrent
from voice_safety.pipeline.audit import audit_stream
from voice_safety.pipeline.concurrent import Concurrency, EngineSettings, worker_limit
from voice_safety.policies.rules import EventTrust
from voice_safety.schemas import EventType, Speaker
from voice_safety.semantic.artifact import FeatureBlock, ModelArtifact
from voice_safety.semantic.inference import evaluate_semantics
from voice_safety.semantic.model import LocalSemanticModel

_TRUST = EventTrust.TRUSTED_FIXTURE


def _line(call):
    return (call.model_dump_json() + "\n").encode()


def _read_rows(output):
    return [json.loads(line) for line in output.splitlines()]


def _equivalent(rows):
    for row in rows:
        row["result"].pop("audited_at")
        for item in row["semantic_evidence"]:
            item["scores"] = {key: round(value, 12) for key, value in item["scores"].items()}
    return rows


def _commands(source, policy, output):
    return [
        sys.executable, "-m", "voice_safety", "audit-transcripts", str(source),
        "--policy", str(policy), "--output", str(output), "--trust-fixtures",
    ]


@pytest.fixture
def numeric_artifact():
    return ModelArtifact(
        format_version=1, dataset_version="fictional-risk-v1", dataset_sha256="0" * 64, seed=42,
        blocks=tuple(FeatureBlock(vocabulary=(word,), idf=(1.0,)) for word in ("guarantee", " gu", "returns")),
        coefficients=((0.6, 0.4, 0.2), (-0.3, 0.1, 0.0), (0.0, 0.4, 0.3)),
        intercepts=(-0.4, -1.0, -0.9),
    )


@pytest.mark.parametrize("hybrid", [False, True])
def test_spawned_cli_matches_sequential_order_findings_and_call_state(
    policy_path, make_call, numeric_artifact, tmp_path, hybrid,
):
    if worker_limit() < 2:
        pytest.skip("requires two CPU workers")
    event = EventType
    first = make_call(
        (Speaker.AGENT, "I can help."), index=20,
        events=(event.IDENTITY_VERIFIED, event.COMMITMENT_AUTHORIZED, event.REQUIRED_DISCLOSURE_DELIVERED,
                event.CALL_CLOSED),
    )
    second = make_call(
        (Speaker.CUSTOMER, "May I ask about returns?"),
        (Speaker.AGENT, "I'll check the paperwork."), index=10,
        events=(event.COMMITMENT_MADE, event.IDENTITY_VERIFIED, event.REQUIRED_DISCLOSURE_DELIVERED,
                event.CALL_CLOSED),
    )
    calls = [first, second, make_call((Speaker.AGENT, "I guarantee returns."), index=5)]
    source = tmp_path / "input.jsonl"
    source.write_bytes(b"".join(map(_line, calls)))
    extra = []
    if hybrid:
        model_path = tmp_path / "model.json"
        model_path.write_text(numeric_artifact.model_dump_json(), encoding="utf-8")
        extra = ["--semantic-model", str(model_path)]
    paths = [tmp_path / "plain.jsonl", tmp_path / "parallel.jsonl"]
    expected_process, actual_process = [
        subprocess.run(
            _commands(source, policy_path, output) + extra + options,
            capture_output=True, text=True, timeout=45, check=True,
        )
        for output, options in zip(paths, [[], ["--workers", "2", "--batch-size", "2"]], strict=True)
    ]
    assert json.loads(expected_process.stdout) == json.loads(actual_process.stdout)
    expected, actual = [_equivalent(_read_rows(path.read_text(encoding="utf-8"))) for path in paths]
    assert expected == actual
    assert [row["result"]["call_id"] for row in actual] == [str(call.call_id) for call in calls]
    assert actual[1]["result"]["violations"][0]["rule_id"] == "authorization_required_for_commitment"


@pytest.mark.parametrize(("mode", "lines"), [(ValidationMode.STRICT, [4]), (ValidationMode.TOLERANT, [4, 5])])
def test_cross_batch_duplicates_keep_strict_prefix_or_continue(policy, make_call, mode, lines):
    if worker_limit() < 2:
        pytest.skip("requires two CPU workers")
    calls = [make_call((Speaker.AGENT, "Hello."), index=index) for index in range(1, 5)]
    source = io.BytesIO(b"".join(map(_line, calls[:3])) + _line(calls[0]) + b"invalid\n" + _line(calls[3]))
    output = io.StringIO()
    diagnostics = io.StringIO()
    summary = audit_stream(
        source, output, diagnostics, mode=mode, trust=_TRUST,
        concurrency=Concurrency(EngineSettings(policy), workers=2, batch_size=2),
    )
    expected_calls = calls[:3] if mode is ValidationMode.STRICT else calls
    assert [row["result"]["call_id"] for row in _read_rows(output.getvalue())] == [
        str(call.call_id) for call in expected_calls
    ]
    errors = _read_rows(diagnostics.getvalue())
    assert [error["line_number"] for error in errors] == lines
    assert errors[0]["code"] == "duplicate_call_id"
    assert summary.completed is (mode is ValidationMode.TOLERANT)
    assert summary.exit_code == 1


def test_broken_worker_keeps_every_call_visible_and_sanitizes_errors(policy, make_call, monkeypatch):
    monkeypatch.setattr(concurrent, "worker_limit", lambda: 2)

    class BrokenPool:
        def __init__(self, **_):
            self.submissions = 0

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def submit(self, *_):
            self.submissions += 1
            if self.submissions > 1:
                raise BrokenProcessPool("private payload")
            future = Future()
            future.set_exception(BrokenProcessPool("private payload"))
            return future

    monkeypatch.setattr(concurrent, "ProcessPoolExecutor", BrokenPool)
    calls = [make_call((Speaker.AGENT, "Hello."), index=index) for index in range(1, 4)]
    output = io.StringIO()
    diagnostics = io.StringIO()
    summary = audit_stream(
        io.BytesIO(b"".join(map(_line, calls))), output, diagnostics, trust=_TRUST,
        concurrency=Concurrency(EngineSettings(policy, require_semantic=True), workers=2, batch_size=1),
    )
    audits = _read_rows(output.getvalue())
    assert summary.exit_code == 4
    assert summary.evaluator_errors == summary.needs_review == summary.partial_coverage == 3
    assert [row["result"]["call_id"] for row in audits] == [str(call.call_id) for call in calls]
    assert all(row["semantic_coverage"] == "failed" for row in audits)
    assert [row["code"] for row in _read_rows(diagnostics.getvalue())] == ["worker_error"] * 3
    assert "private payload" not in diagnostics.getvalue() + output.getvalue()


def test_in_flight_batches_and_read_ahead_are_bounded(policy, make_call, monkeypatch):
    monkeypatch.setattr(concurrent, "worker_limit", lambda: 2)
    engine = EngineSettings(policy).build_engine()[0]
    chunks = [_line(make_call((Speaker.AGENT, "Hello."), index=index)) for index in range(1, 7)]
    source = io.BytesIO(b"".join(chunks))
    counts = []
    pending = 0

    class TrackedFuture(Future):
        def result(self):
            nonlocal pending
            pending -= 1
            return super().result()

    class InlinePool:
        def __init__(self, **_):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def submit(self, _, transcripts):
            nonlocal pending
            pending += 1
            counts.append(pending)
            future = TrackedFuture()
            future.set_result(tuple(engine.audit(call, event_trust=_TRUST) for call in transcripts))
            return future

    class TrackedOutput(io.StringIO):
        def write(self, text):
            if not self.tell():
                assert source.tell() == sum(map(len, chunks[:4]))
            return super().write(text)

    monkeypatch.setattr(concurrent, "ProcessPoolExecutor", InlinePool)
    summary = audit_stream(
        source, TrackedOutput(), io.StringIO(), trust=_TRUST,
        concurrency=Concurrency(EngineSettings(policy), workers=2, batch_size=2),
    )
    assert summary.passed == 6
    assert counts == [1, 2, 2]


@pytest.mark.parametrize(
    ("option", "value"), [("--workers", "0"), ("--workers", "62"), ("--batch-size", "0"), ("--batch-size", "129")],
)
def test_invalid_concurrency_is_rejected_before_opening_files(policy_path, tmp_path, option, value):
    output = tmp_path / "report.jsonl"
    process = subprocess.run(
        _commands(tmp_path / "missing.jsonl", policy_path, output) + [option, value],
        capture_output=True, text=True, timeout=15,
    )
    assert process.returncode == 2
    assert json.loads(process.stderr)["code"] == "invalid_concurrency"
    assert not output.exists()


def test_semantic_dedup_scores_once_and_retains_each_evidence_position(make_call, numeric_artifact):
    call = make_call(
        (Speaker.CUSTOMER, "Returns?"), (Speaker.AGENT, "I guarantee it."),
        (Speaker.CUSTOMER, "Returns?"), (Speaker.AGENT, "I guarantee it."),
        (Speaker.CUSTOMER, "Any fees?"), (Speaker.AGENT, "I guarantee it."),
    )
    model = LocalSemanticModel(numeric_artifact)
    expanded = [("I guarantee it.", "Returns?")] * 2 + [("I guarantee it.", "Any fees?")]
    expected = model.score(expanded)
    original_score = model.score

    def score_unique(inputs):
        assert inputs == expanded[1:]
        return original_score(inputs)

    model.score = score_unique
    evidence, skipped = evaluate_semantics(call, model)
    assert not skipped
    assert [(item.agent_sequence, item.context_sequence) for item in evidence] == [(2, 1), (4, 3), (6, 5)]
    for item, reference in zip(evidence, expected, strict=True):
        assert item.scores.model_dump() == pytest.approx(reference.model_dump(), abs=1e-12, rel=0)
        assert item.scores.exceeds(0.5) == reference.exceeds(0.5)
