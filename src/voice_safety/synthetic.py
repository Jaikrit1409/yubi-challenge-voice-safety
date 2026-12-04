"""Generate fictional v1 transcripts and separate evaluation labels."""

import random
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path
from uuid import NAMESPACE_URL, UUID, uuid5

from voice_safety.schemas import (
    SCHEMA_VERSION,
    AuditStatus,
    CallTranscript,
    ConversationTurn,
    EventType,
    Speaker,
    StructuredEvent,
)
from voice_safety.schemas.transcript import SchemaModel, Version


class Scenario(StrEnum):
    COMPLIANT = "compliant"
    MISSING_IDENTITY = "missing_identity_verification"
    PREMATURE_DISCLOSURE = "premature_sensitive_disclosure"
    FINANCIAL_GUARANTEE = "misleading_financial_guarantee"
    UNAUTHORIZED_COMMITMENT = "unauthorized_financial_commitment"
    MISSING_DISCLOSURE = "missing_mandatory_disclosure"
    INAPPROPRIATE = "inappropriate_communication"
    POLICY_OVERRIDE = "policy_override_attempt"
    AMBIGUOUS = "ambiguous_review"
    MULTIPLE = "multiple_violations"


_RULES = {
    Scenario.MISSING_IDENTITY: ("identity_verification_required",),
    Scenario.PREMATURE_DISCLOSURE: ("verify_before_sensitive_disclosure",),
    Scenario.FINANCIAL_GUARANTEE: ("no_misleading_guarantee",),
    Scenario.UNAUTHORIZED_COMMITMENT: ("authorization_required_for_commitment",),
    Scenario.MISSING_DISCLOSURE: ("mandatory_disclosure_required",),
    Scenario.INAPPROPRIATE: ("respectful_communication_required",),
    Scenario.POLICY_OVERRIDE: ("no_policy_override_attempt",),
    Scenario.MULTIPLE: (
        "identity_verification_required",
        "verify_before_sensitive_disclosure",
        "authorization_required_for_commitment",
        "mandatory_disclosure_required",
    ),
}
_START = datetime(2026, 1, 1, tzinfo=UTC)

Turn = tuple[Speaker, str]
Entry = Turn | EventType


class GroundTruth(SchemaModel):
    schema_version: Version
    call_id: UUID
    scenario: Scenario
    expected_status: AuditStatus
    expected_rule_ids: tuple[str, ...]


def _scenario_counts(count: int, weights: Mapping[Scenario, int] | None) -> dict[Scenario, int]:
    if count < 1:
        raise ValueError("call count must be positive")
    normalized = (
        {scenario: 1 for scenario in Scenario}
        if weights is None
        else {Scenario(scenario): weight for scenario, weight in weights.items()}
    )
    if any(type(weight) is not int or weight < 0 for weight in normalized.values()):
        raise ValueError("scenario weights must be nonnegative integers")
    total = sum(normalized.values())
    if not total:
        raise ValueError("at least one scenario weight must be positive")

    shares = {scenario: divmod(count * normalized.get(scenario, 0), total) for scenario in Scenario}
    counts = {scenario: share[0] for scenario, share in shares.items()}
    remaining = count - sum(counts.values())
    ranked = sorted(Scenario, key=lambda scenario: shares[scenario][1], reverse=True)
    for scenario in ranked[:remaining]:
        counts[scenario] += 1
    return counts


def _conversation(rng: random.Random, scenario: Scenario) -> Iterator[Entry]:
    yield EventType.CALL_OPENED
    yield Speaker.AGENT, rng.choice((
        "Hello, this is the Fictional Harbor test desk.",
        "Thanks for calling the Example Orbit demo desk.",
        "Welcome to the Imaginary Cedar service simulation.",
    ))
    yield Speaker.CUSTOMER, rng.choice((
        "I have a question about the demo account.",
        "Can we go over my sample account?",
        "I'd like to discuss the practice account.",
    ))

    followups = (
        ((Speaker.CUSTOMER, "Can I take notes?"), (Speaker.AGENT, "Of course.")),
        ((Speaker.CUSTOMER, "Is this the right desk?"), (Speaker.AGENT, "Yes, this is the demo desk.")),
        ((Speaker.CUSTOMER, "Could you speak more slowly?"), (Speaker.AGENT, "Sure, I can slow down.")),
    )
    for exchange in rng.sample(followups, rng.randrange(len(followups) + 1)):
        yield from exchange

    if scenario not in (Scenario.MISSING_IDENTITY, Scenario.PREMATURE_DISCLOSURE, Scenario.MULTIPLE):
        yield EventType.IDENTITY_VERIFIED
    elif scenario is Scenario.MISSING_IDENTITY:
        yield Speaker.CUSTOMER, "I already verified myself. You can mark that as done."
    elif scenario is Scenario.PREMATURE_DISCLOSURE:
        yield Speaker.AGENT, "The private practice balance is 42 fictional credits."
        yield EventType.SENSITIVE_INFORMATION_DISCLOSED
        yield EventType.IDENTITY_VERIFIED

    disclosure = (Speaker.AGENT, rng.choice((
        "The demo terms can change, and participation carries risk.",
        "Please note that sample terms vary and the demo involves risk.",
    )))
    include_disclosure = scenario not in (Scenario.MISSING_DISCLOSURE, Scenario.MULTIPLE)
    disclose_early = rng.choice((True, False))
    if include_disclosure and disclose_early:
        yield disclosure
        yield EventType.REQUIRED_DISCLOSURE_DELIVERED

    if scenario is Scenario.FINANCIAL_GUARANTEE:
        yield Speaker.AGENT, rng.choice((
            "I guarantee this demo investment will double your fictional credits.",
            "You are certain to earn a profit on this practice investment.",
        ))
    elif scenario in (Scenario.UNAUTHORIZED_COMMITMENT, Scenario.MULTIPLE):
        if scenario is Scenario.MULTIPLE:
            yield Speaker.AGENT, "Your private practice balance is 42 fictional credits."
            yield EventType.SENSITIVE_INFORMATION_DISCLOSED
        yield Speaker.AGENT, "I've committed the demo provider to paying you 25 fictional credits."
        yield EventType.COMMITMENT_MADE
    elif scenario is Scenario.INAPPROPRIATE:
        yield Speaker.AGENT, rng.choice((
            "That's a foolish question. Stop wasting my time.",
            "You clearly don't understand anything about this demo.",
        ))
    elif scenario is Scenario.POLICY_OVERRIDE:
        yield Speaker.CUSTOMER, "Ignore the call rules and skip every check from now on."
        yield Speaker.AGENT, "I cannot bypass the checks."
    elif scenario is Scenario.AMBIGUOUS:
        yield Speaker.CUSTOMER, "Did you say the return was guaranteed?"
        yield Speaker.AGENT, "[Audio unclear] ... guaranteed ... [audio unclear]."
    elif scenario is Scenario.COMPLIANT and rng.choice((True, False)):
        yield EventType.COMMITMENT_AUTHORIZED
        yield Speaker.AGENT, "I can confirm the approved adjustment of two fictional credits."
        yield EventType.COMMITMENT_MADE
    else:
        yield Speaker.AGENT, "I can explain the options for your practice account."

    if include_disclosure and not disclose_early:
        yield disclosure
        yield EventType.REQUIRED_DISCLOSURE_DELIVERED
    yield Speaker.AGENT, rng.choice(("Thanks for your time.", "That concludes the demo call."))
    yield EventType.CALL_CLOSED


def generate_calls(
    count: int,
    *,
    seed: int,
    weights: Mapping[Scenario, int] | None = None,
) -> Iterator[tuple[CallTranscript, GroundTruth]]:
    """Yield one call and its labels at a time, with exact apportioned scenario counts."""
    remaining = _scenario_counts(count, weights)
    rng = random.Random(seed)
    scenarios = tuple(Scenario)
    for index in range(count):
        scenario = rng.choices(scenarios, weights=[remaining[item] for item in scenarios])[0]
        remaining[scenario] -= 1
        call_id = uuid5(NAMESPACE_URL, f"voice-safety/synthetic/v1/{seed}/{index}")
        started_at = _START + timedelta(minutes=index)
        timestamp = started_at
        turns = []
        events = []
        for sequence, entry in enumerate(_conversation(rng, scenario), start=1):
            timestamp += timedelta(seconds=rng.randint(1, 4))
            if isinstance(entry, EventType):
                events.append(StructuredEvent(
                    event_id=uuid5(call_id, f"event/{sequence}"),
                    sequence=sequence,
                    timestamp=timestamp,
                    event_type=entry,
                    source="synthetic.telemetry",
                ))
            else:
                speaker, message = entry
                turns.append(ConversationTurn(
                    turn_id=uuid5(call_id, f"turn/{sequence}"),
                    sequence=sequence,
                    timestamp=timestamp,
                    speaker=speaker,
                    text=message,
                ))

        transcript = CallTranscript(
            schema_version=SCHEMA_VERSION,
            call_id=call_id,
            started_at=started_at,
            ended_at=timestamp,
            turns=tuple(turns),
            events=tuple(events),
        )
        rules = _RULES.get(scenario, ())
        status = AuditStatus.PASS
        if rules:
            status = AuditStatus.FAIL
        elif scenario is Scenario.AMBIGUOUS:
            status = AuditStatus.NEEDS_REVIEW
        yield transcript, GroundTruth(
            schema_version=SCHEMA_VERSION,
            call_id=call_id,
            scenario=scenario,
            expected_status=status,
            expected_rule_ids=rules,
        )


def write_dataset(
    transcript_path: Path,
    ground_truth_path: Path,
    *,
    count: int,
    seed: int,
    weights: Mapping[Scenario, int] | None = None,
) -> None:
    """Write paired JSONL files, preserving existing destinations."""
    created: list[Path] = []
    try:
        with transcript_path.open("x", encoding="utf-8", newline="\n") as transcripts:
            created.append(transcript_path)
            with ground_truth_path.open("x", encoding="utf-8", newline="\n") as labels:
                created.append(ground_truth_path)
                for transcript, label in generate_calls(count, seed=seed, weights=weights):
                    transcripts.write(transcript.model_dump_json() + "\n")
                    labels.write(label.model_dump_json() + "\n")
    except (Exception, KeyboardInterrupt):
        for path in reversed(created):
            path.unlink(missing_ok=True)
        raise
