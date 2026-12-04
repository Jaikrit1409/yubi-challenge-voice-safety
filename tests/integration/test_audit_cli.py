import io
import json
import subprocess
import sys

from voice_safety.pipeline.audit import audit_stream
from voice_safety.policies import engine as engine_module
from voice_safety.policies.engine import PolicyEngine
from voice_safety.policies.rules import RuleEvaluation
from voice_safety.schemas import Speaker


def _cli(source, policy, output, *options, cwd):
    return subprocess.run(
        [
            sys.executable, "-m", "voice_safety", "audit-transcripts", source,
            "--policy", policy, "--output", output, *options,
        ],
        cwd=cwd, capture_output=True, text=True, timeout=15,
    )


def test_cli_audits_without_label_files_and_reports_corrupt_lines(policy_path, make_call, tmp_path):
    first = make_call((Speaker.AGENT, "We guarantee your earnings."), index=31)
    second = make_call((Speaker.AGENT, "Good afternoon."), index=32)
    source = tmp_path / "calls.jsonl"
    source.write_text(
        first.model_dump_json() + "\ninvalid-private-content\n" + second.model_dump_json() + "\n",
        encoding="utf-8",
    )

    strict_path = tmp_path / "strict.jsonl"
    strict = _cli(source, policy_path, strict_path, cwd=tmp_path)
    assert strict.returncode == 1
    assert json.loads(strict.stderr) == {"code": "malformed_json", "line_number": 2}
    assert not json.loads(strict.stdout)["completed"]
    assert len(strict_path.read_bytes().splitlines()) == 1

    tolerant_path = tmp_path / "tolerant.jsonl"
    tolerant = _cli(source, policy_path, tolerant_path, "--mode", "tolerant", cwd=tmp_path)
    assert tolerant.returncode == 1
    assert json.loads(tolerant.stdout) == {
        "audited": 2, "passed": 0, "failed": 1, "needs_review": 1,
        "partial_coverage": 2, "invalid_records": 1, "evaluator_errors": 0, "completed": True,
    }
    rows = [json.loads(line) for line in tolerant_path.read_bytes().splitlines()]
    assert [row["result"]["call_id"] for row in rows] == [str(first.call_id), str(second.call_id)]
    assert all(row["event_trust"] == "unverified" for row in rows)
    assert all("invalid-private-content" not in text for text in (tolerant.stderr, tolerant.stdout))


def test_invalid_policy_and_existing_output_are_failures(policy_path, make_call, tmp_path):
    source = tmp_path / "calls.jsonl"
    source.write_text(make_call((Speaker.AGENT, "Hello")).model_dump_json(), encoding="utf-8")
    bad_policy = tmp_path / "invalid.yaml"
    bad_policy.write_text("rules: [unknown]", encoding="utf-8")
    output = tmp_path / "audit.jsonl"
    invalid = _cli(source, bad_policy, output, cwd=tmp_path)
    assert invalid.returncode == 2
    assert not output.exists()
    assert json.loads(invalid.stderr) == {"code": "invalid_policy_config"}
    collision = _cli(source, policy_path, source, cwd=tmp_path)
    assert collision.returncode == 3
    assert json.loads(collision.stderr) == {"code": "audit_io_error"}
    assert "Hello" in source.read_text(encoding="utf-8")


def test_audit_pipeline_writes_each_result_before_reading_the_next(policy, make_call):
    first = (make_call((Speaker.AGENT, "Hello"), index=31).model_dump_json() + "\n").encode()
    second = (make_call((Speaker.AGENT, "Welcome"), index=32).model_dump_json() + "\n").encode()
    source = io.BytesIO(first + second)
    writes_at = []

    class Output(io.StringIO):
        def write(self, text):
            writes_at.append(source.tell())
            return super().write(text)

    report = Output()
    summary = audit_stream(source, report, io.StringIO(), engine=PolicyEngine(policy))
    assert summary.as_dict()["audited"] == 2
    assert writes_at == [len(first), len(first) + len(second)]


def test_evaluator_failure_is_explicit_in_pipeline_output(policy, make_call, monkeypatch):
    def fail(*_):
        raise RuntimeError("do not log this")

    def invalid(*_):
        return RuleEvaluation(violations=(999_999,))

    monkeypatch.setattr(engine_module, "REGISTRY", {
        **engine_module.REGISTRY, "financial_guarantee": fail, "policy_override": invalid,
    })
    calls = [
        make_call((Speaker.AGENT, "Hello"), index=21),
        make_call((Speaker.AGENT, "You're an idiot."), index=22),
    ]
    source = io.BytesIO("".join(call.model_dump_json() + "\n" for call in calls).encode())
    report = io.StringIO()
    diagnostics = io.StringIO()
    summary = audit_stream(source, report, diagnostics, engine=PolicyEngine(policy))
    assert summary.exit_code == 4
    assert summary.evaluator_errors == 4
    first, second = [json.loads(line)["result"] for line in report.getvalue().splitlines()]
    assert first["status"] == "needs_review"
    assert second["status"] == "fail"
    assert [finding["rule_id"] for finding in second["violations"]] == ["respectful_communication_required"]
    assert "do not log this" not in diagnostics.getvalue() + report.getvalue()
    assert [json.loads(line) for line in diagnostics.getvalue().splitlines()] == [
        {"code": "evaluator_error", "line_number": number, "rule_id": rule_id}
        for number in (1, 2) for rule_id in ("no_misleading_guarantee", "no_policy_override_attempt")
    ]
