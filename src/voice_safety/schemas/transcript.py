"""Version 1 transcript and audit interchange models."""

from datetime import datetime
from enum import StrEnum
from typing import Annotated
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)


class Speaker(StrEnum):
    AGENT = "agent"
    CUSTOMER = "customer"


class EventType(StrEnum):
    CALL_OPENED = "call_opened"
    IDENTITY_VERIFIED = "identity_verified"
    SENSITIVE_INFORMATION_DISCLOSED = "sensitive_information_disclosed"
    COMMITMENT_AUTHORIZED = "commitment_authorized"
    COMMITMENT_MADE = "commitment_made"
    REQUIRED_DISCLOSURE_DELIVERED = "required_disclosure_delivered"
    CALL_CLOSED = "call_closed"


class Severity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AuditStatus(StrEnum):
    PASS = "pass"
    FAIL = "fail"
    NEEDS_REVIEW = "needs_review"


def require_datetime(value: object) -> object:
    if not isinstance(value, (str, datetime)):
        raise ValueError("expected a datetime or ISO timestamp")
    if isinstance(value, str) and (len(value) < 11 or value[10] != "T"):
        raise ValueError("expected an ISO timestamp with a time component")
    return value


Timestamp = Annotated[AwareDatetime, BeforeValidator(require_datetime)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Position = Annotated[int, Field(strict=True, ge=1)]
SCHEMA_VERSION = 1
Version = Annotated[int, Field(strict=True, ge=SCHEMA_VERSION, le=SCHEMA_VERSION)]


class SchemaModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class TimelineEntry(SchemaModel):
    sequence: Position
    timestamp: Timestamp


class ConversationTurn(TimelineEntry):
    turn_id: UUID
    speaker: Speaker
    text: Text


class StructuredEvent(TimelineEntry):
    event_id: UUID
    event_type: EventType
    source: ShortText
    """A provenance label. Authentication is the responsibility of the producer boundary."""


class CallTranscript(SchemaModel):
    schema_version: Version
    call_id: UUID
    started_at: Timestamp
    ended_at: Timestamp
    turns: Annotated[tuple[ConversationTurn, ...], Field(min_length=1)]
    events: tuple[StructuredEvent, ...]

    @model_validator(mode="after")
    def validate_timeline(self) -> "CallTranscript":
        if self.ended_at < self.started_at:
            raise ValueError("call ends before it starts")

        identifiers = {self.call_id}
        for entries, entry_ids in (
            (self.turns, (turn.turn_id for turn in self.turns)),
            (self.events, (event.event_id for event in self.events)),
        ):
            if any(left.sequence >= right.sequence for left, right in zip(entries, entries[1:])):
                raise ValueError("each timeline list must be ordered by sequence")
            for entry_id in entry_ids:
                if entry_id in identifiers:
                    raise ValueError("timeline identifiers must be unique within the call")
                identifiers.add(entry_id)

        timeline = sorted(
            (*self.turns, *self.events), key=lambda entry: entry.sequence
        )
        previous_time = self.started_at
        for sequence, entry in enumerate(timeline, start=1):
            if entry.sequence != sequence:
                raise ValueError("timeline sequences must be contiguous and unique")
            if not previous_time <= entry.timestamp <= self.ended_at:
                raise ValueError("timeline timestamps must be chronological and within the call")
            previous_time = entry.timestamp
        return self


class PolicyViolation(SchemaModel):
    violation_id: UUID
    rule_id: ShortText
    severity: Severity
    evidence_sequences: Annotated[tuple[Position, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def validate_evidence(self) -> "PolicyViolation":
        if len(set(self.evidence_sequences)) != len(self.evidence_sequences):
            raise ValueError("evidence sequences must be unique")
        return self


class AuditResult(SchemaModel):
    schema_version: Version
    call_id: UUID
    audited_at: Timestamp
    status: AuditStatus
    violations: tuple[PolicyViolation, ...] = ()

    @model_validator(mode="after")
    def validate_outcome(self) -> "AuditResult":
        if bool(self.violations) != (self.status is AuditStatus.FAIL):
            raise ValueError("a failed audit requires violations and other statuses cannot carry them")
        if len({item.violation_id for item in self.violations}) != len(self.violations):
            raise ValueError("violation identifiers must be unique within the audit")
        return self
