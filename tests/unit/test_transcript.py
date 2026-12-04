import json
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from pydantic import ValidationError

from voice_safety.schemas import AuditResult, CallTranscript
from voice_safety.synthetic import Scenario, generate_calls


@pytest.fixture
def payload():
    call, _ = next(generate_calls(1, seed=23, weights={Scenario.COMPLIANT: 1}))
    return json.loads(call.model_dump_json())


def test_valid_transcript_round_trip(payload):
    call = CallTranscript.model_validate(payload)
    assert call.started_at.utcoffset().total_seconds() == 0
    assert CallTranscript.model_validate_json(call.model_dump_json()) == call


@pytest.mark.parametrize("timestamp", ["2026-01-01T00:00:00", "invalid", 0, "2026-01-01"])
def test_reject_invalid_timestamp(payload, timestamp):
    payload["started_at"] = timestamp
    with pytest.raises(ValidationError):
        CallTranscript.model_validate(payload)


def test_accept_equivalent_timezone_offsets(payload):
    payload["started_at"] = "2025-12-31T19:00:00-05:00"
    assert CallTranscript.model_validate(payload).started_at == datetime(2026, 1, 1, tzinfo=UTC)


@pytest.mark.parametrize(
    "change",
    [
        {"schema_version": 2},
        {"schema_version": True},
        {"unexpected": None},
        {"call_id": "invalid"},
        {"turns": []},
        {"ended_at": "2025-12-31T23:59:59Z"},
    ],
)
def test_reject_invalid_envelope(payload, change):
    payload.update(change)
    with pytest.raises(ValidationError):
        CallTranscript.model_validate(payload)


@pytest.mark.parametrize(
    ("field", "value"),
    [("speaker", "operator"), ("text", " "), ("sequence", "2"), ("source", "claimed")],
)
def test_reject_invalid_turn_fields(payload, field, value):
    payload["turns"][0][field] = value
    with pytest.raises(ValidationError):
        CallTranscript.model_validate(payload)


def test_duplicate_entry_ids(payload):
    payload["events"][0]["event_id"] = payload["turns"][0]["turn_id"]
    with pytest.raises(ValidationError, match="identifiers must be unique"):
        CallTranscript.model_validate(payload)


def test_wrong_turn_order(payload):
    payload["turns"].reverse()
    with pytest.raises(ValidationError, match="ordered by sequence"):
        CallTranscript.model_validate(payload)


def test_duplicate_sequence_across_turns_and_events(payload):
    payload["events"][0]["sequence"] = payload["turns"][0]["sequence"]
    with pytest.raises(ValidationError, match="contiguous and unique"):
        CallTranscript.model_validate(payload)


def test_nonchronological_timestamp(payload):
    payload["turns"][0]["timestamp"] = payload["ended_at"]
    with pytest.raises(ValidationError, match="chronological"):
        CallTranscript.model_validate(payload)


def test_audit_result_supports_multiple_distinct_violations():
    result = {
        "schema_version": 1,
        "call_id": uuid4(),
        "audited_at": datetime.now(UTC),
        "status": "fail",
        "violations": [
            {"violation_id": uuid4(), "rule_id": "identity", "severity": "high", "evidence_sequences": [2]},
            {"violation_id": uuid4(), "rule_id": "disclosure", "severity": "medium", "evidence_sequences": [3]},
        ],
    }
    assert len(AuditResult.model_validate(result).violations) == 2
    with pytest.raises(ValidationError, match="failed audit requires violations"):
        AuditResult.model_validate({**result, "status": "pass"})
    result["violations"][1]["violation_id"] = result["violations"][0]["violation_id"]
    with pytest.raises(ValidationError, match="violation identifiers"):
        AuditResult.model_validate(result)
