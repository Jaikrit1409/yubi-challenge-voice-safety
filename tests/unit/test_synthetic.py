import json
from collections import Counter

import pytest

from voice_safety.ingestion.jsonl import read_transcripts
from voice_safety.schemas import AuditStatus, EventType
from voice_safety.synthetic import GroundTruth, Scenario, generate_calls, write_dataset


def test_written_dataset_is_reproducible_and_labels_are_separate(tmp_path):
    pairs = [(tmp_path / f"call{i}.jsonl", tmp_path / f"labels{i}.jsonl") for i in range(2)]
    for transcripts, labels in pairs:
        write_dataset(transcripts, labels, count=20, seed=42)
    for left, right in zip(*pairs):
        assert left.read_bytes() == right.read_bytes()

    calls_file, labels_file = pairs[0]
    with calls_file.open("rb") as source, labels_file.open(encoding="utf-8") as labels:
        distribution = Counter()
        for record, raw_label in zip(read_transcripts(source), labels, strict=True):
            label = GroundTruth.model_validate_json(raw_label)
            assert record.transcript.call_id == label.call_id
            assert {"scenario", "expected_status", "expected_rule_ids"}.isdisjoint(
                json.loads(record.transcript.model_dump_json())
            )
            distribution[label.scenario] += 1
    assert distribution == dict.fromkeys(Scenario, 2)


def test_configurable_scenario_distribution_and_seed():
    weights = {Scenario.COMPLIANT: 1, Scenario.AMBIGUOUS: 2}
    calls = list(generate_calls(15, seed=10, weights=weights))
    assert Counter(label.scenario for _, label in calls) == {
        Scenario.COMPLIANT: 5, Scenario.AMBIGUOUS: 10,
    }
    assert any(label.expected_status is AuditStatus.NEEDS_REVIEW for _, label in calls)
    assert calls != list(generate_calls(15, seed=11, weights=weights))


def test_generation_is_lazy_for_large_counts():
    first, label = next(generate_calls(2_000_000, seed=1))
    assert first.call_id == label.call_id


def test_multiple_violations_and_evidence_order():
    call, label = next(generate_calls(1, seed=11, weights={Scenario.MULTIPLE: 1}))
    assert label.expected_status is AuditStatus.FAIL
    assert len(label.expected_rule_ids) == 4
    events = {event.event_type for event in call.events}
    assert EventType.COMMITMENT_MADE in events
    assert EventType.SENSITIVE_INFORMATION_DISCLOSED in events
    assert EventType.COMMITMENT_AUTHORIZED not in events

    call, _ = next(generate_calls(1, seed=11, weights={Scenario.PREMATURE_DISCLOSURE: 1}))
    positions = {event.event_type: event.sequence for event in call.events}
    assert positions[EventType.SENSITIVE_INFORMATION_DISCLOSED] < positions[EventType.IDENTITY_VERIFIED]


def test_conversation_claim_does_not_create_structured_event():
    call, _ = next(generate_calls(1, seed=10, weights={Scenario.MISSING_IDENTITY: 1}))
    assert any("already verified" in turn.text for turn in call.turns)
    assert not any(event.event_type is EventType.IDENTITY_VERIFIED for event in call.events)


def test_existing_label_file_is_preserved(tmp_path):
    transcripts = tmp_path / "calls.jsonl"
    labels = tmp_path / "labels.jsonl"
    labels.write_text("original", encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_dataset(transcripts, labels, count=1, seed=0)
    assert not transcripts.exists()
    assert labels.read_text(encoding="utf-8") == "original"
