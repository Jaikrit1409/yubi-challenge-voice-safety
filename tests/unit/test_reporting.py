import io
import json
import re
import subprocess
import sys

from voice_safety.policies.engine import PolicyEngine
from voice_safety.policies.rules import EventTrust
from voice_safety.reporting import aggregate as reporting
from voice_safety.reporting.render import generate_report
from voice_safety.schemas import Speaker


def _row(policy, make_call, message, index):
    call = make_call((Speaker.AGENT, message), index=index)
    return json.loads(PolicyEngine(policy).audit(call, event_trust=EventTrust.TRUSTED_FIXTURE).model_dump_json())


def _lines(*rows):
    return b"".join(json.dumps(row).encode() + b"\n" for row in rows)


def _payload(html):
    return json.loads(re.search(r'id="report-data">([^<]+)</script>', html).group(1))


def test_aggregates_calls_findings_and_semantic_review_separately(policy, make_call):
    passed = _row(policy, make_call, "I can explain the form.", 1)
    failed = _row(policy, make_call, "We guarantee your return.", 2)
    review = _row(policy, make_call, "[Inaudible]", 3)
    review["review_reasons"] += [
        {"rule_id": "semantic_risk_detection", "code": "semantic_risk", "evidence_sequence": 1},
        {"rule_id": "semantic_risk_detection", "code": "semantic_error", "evidence_sequence": None},
    ]
    review["coverage"] = "partial"
    for row, latency in zip((passed, failed, review), (1, 3, 5), strict=True):
        row["processing_duration_ms"] = latency
        row["semantic_model_id"] = "a" * 64
    result = reporting.aggregate(io.BytesIO(_lines(passed, failed, review)))
    assert result["total"] == 3
    assert result["status"] == {"pass": 1, "fail": 1, "needs_review": 1}
    assert result["rules"] == {"no_misleading_guarantee": 1}
    assert result["severity"]["high"] == 1
    assert result["semantic_review_calls"] == result["semantic_review_flags"] == 1
    assert result["partial_coverage"] == result["processing_errors"] == result["processing_error_calls"] == 1
    assert result["latency"]["mean_ms"] == 3 and result["latency"]["p99_ms"] == 5
    assert result["policy_versions"] == {policy.policy_version: 3}
    assert result["model_ids"] == {"a" * 64: 3}


def test_empty_malformed_and_oversized_rows_are_counted_without_losing_valid_rows(policy, make_call, monkeypatch):
    row = _lines(_row(policy, make_call, "Hello.", 1))
    monkeypatch.setattr(reporting, "_MAX_LINE", len(row) + 10)
    assert reporting.aggregate(io.BytesIO())["latency"] is None
    result = reporting.aggregate(io.BytesIO(b"\xff\n{}\n" + b"x" * (len(row) + 20) + b"\n" + row))
    assert result["malformed_rows"] == 3 and result["total"] == 1


def test_details_and_groups_are_bounded(policy, make_call, monkeypatch):
    monkeypatch.setattr(reporting, "_GROUP_LIMIT", 2)
    rows = [_row(policy, make_call, "We guarantee your return.", index) for index in range(1, 7)]
    for index, row in enumerate(rows):
        row["result"]["violations"][0]["rule_id"] = f"rule_{index}"
    result = reporting.aggregate(io.BytesIO(_lines(*rows)), max_details=2)
    assert result["violations"] == result["total"] == 6
    assert result["rules"] == {"rule_0": 1, "rule_1": 1, "[additional values]": 4}
    assert [row["call_id"] for row in result["details"]] == [row["result"]["call_id"] for row in rows[:2]]
    assert reporting.aggregate(io.BytesIO(_lines(*rows)), max_details=0)["details"] == []


def test_report_keeps_untrusted_markup_and_private_text_out_of_html(policy, make_call, tmp_path):
    row = _row(policy, make_call, "We guarantee your return.", 1)
    row["result"]["violations"][0]["rule_id"] = "</script><img src=x onerror=alert(1)>"
    row["finding_provenance"][0]["explanation"] = "private transcript fragment </script><script>alert(1)</script>"
    row["semantic_model_id"] = "</script>secret"
    source, output = tmp_path / "audit.jsonl", tmp_path / "dashboard.html"
    source.write_bytes(_lines(row))
    generate_report(source, output)
    html = output.read_text(encoding="utf-8")
    assert "<img src=x" not in html and "private transcript fragment" not in html
    assert "alert(1)" not in html and "innerHTML" not in html
    assert "Content-Security-Policy" in html and "textContent" in html
    assert _payload(html)["details"][0]["findings"][0]["rule"] == "other_rule"


def test_cli_reports_malformed_rows_with_exit_one_and_preserves_output(policy, make_call, tmp_path):
    source, output = tmp_path / "audit.jsonl", tmp_path / "report.html"
    source.write_bytes(_lines(_row(policy, make_call, "[Inaudible]", 1)) + b"bad\n")
    command = [sys.executable, "-m", "voice_safety", "generate-report", str(source), "--output", str(output)]
    result = subprocess.run(command, capture_output=True, text=True, timeout=15)
    assert result.returncode == 1
    assert json.loads(result.stdout) == {"audited": 1, "malformed_rows": 1, "embedded_calls": 1}
    assert _payload(output.read_text(encoding="utf-8"))["status"]["needs_review"] == 1
    assert subprocess.run(command, capture_output=True, timeout=15).returncode == 3
