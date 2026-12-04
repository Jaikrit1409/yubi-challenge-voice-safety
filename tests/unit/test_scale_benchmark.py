import json
from array import array
from importlib import import_module
from pathlib import Path

import pytest


@pytest.fixture
def runner(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "benchmarks"))
    return import_module("run_scale")


def _write(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
    return path


def _audit(call_id, *, score=0.25, position=2, timestamp="first"):
    return {
        "result": {"call_id": call_id, "audited_at": timestamp, "violations": [{"evidence_sequences": [position]}]},
        "review_reasons": [{"rule_id": "example", "evidence_sequence": position}],
        "semantic_evidence": [{"agent_sequence": position, "scores": {"risk": score}}],
    }


def test_output_equivalence_checks_input_and_ignores_only_timestamp_and_score_noise(runner, tmp_path):
    source = _write(tmp_path / "input.jsonl", [{"call_id": "a"}, {"call_id": "b"}])
    reference = _write(tmp_path / "seq.jsonl", [_audit("a"), _audit("b")])
    candidate = _write(
        tmp_path / "parallel.jsonl",
        [_audit("a", score=0.25 + 5e-13, timestamp="later"), _audit("b")],
    )
    runner.verify_outputs(source, reference)
    runner.verify_outputs(source, reference, candidate)


@pytest.mark.parametrize(
    "rows",
    [
        [_audit("b"), _audit("a")],
        [_audit("a")],
        [_audit("a", position=3), _audit("b")],
        [_audit("a", score=0.25 + 1e-8), _audit("b")],
    ],
)
def test_output_equivalence_rejects_order_loss_and_changed_findings(runner, tmp_path, rows):
    source = _write(tmp_path / "input.jsonl", [{"call_id": "a"}, {"call_id": "b"}])
    reference = _write(tmp_path / "seq.jsonl", [_audit("a"), _audit("b")])
    candidate = _write(tmp_path / "parallel.jsonl", rows)
    with pytest.raises((ValueError, RuntimeError)):
        runner.verify_outputs(source, reference, candidate)


def test_latency_aggregation_uses_all_worker_samples_and_nearest_rank(runner, tmp_path):
    for number, values in enumerate(([3, 1], [4, 2])):
        with (tmp_path / f"{number}.bin").open("wb") as handle:
            array("Q", [value * 1_000_000 for value in values]).tofile(handle)
    assert runner._engine_timings(tmp_path, 4) == {
        "samples": 4, "mean_ms": 2.5, "p50_ms": 2.0, "p95_ms": 4.0, "p99_ms": 4.0,
    }
    with pytest.raises(RuntimeError, match="expected 3"):
        runner._engine_timings(tmp_path, 3)
