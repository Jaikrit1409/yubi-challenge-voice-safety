"""Sequence-ordered safety transitions over a trusted, complete call."""

from collections.abc import Iterable
from dataclasses import dataclass

from voice_safety.schemas import EventType, StructuredEvent


@dataclass(frozen=True, slots=True)
class TemporalFindings:
    premature_disclosures: tuple[int, ...]
    unauthorized_commitments: tuple[int, ...]


def scan_temporal_events(events: Iterable[StructuredEvent]) -> TemporalFindings:
    """Scan one call in validated sequence order, retaining the offending positions."""
    identity_verified = False
    authorization_pending = False
    disclosures = []
    commitments = []
    for event in events:
        match event.event_type:
            case EventType.IDENTITY_VERIFIED:
                identity_verified = True
            case EventType.SENSITIVE_INFORMATION_DISCLOSED if not identity_verified:
                disclosures.append(event.sequence)
            case EventType.COMMITMENT_AUTHORIZED:
                authorization_pending = True
            case EventType.COMMITMENT_MADE:
                if not authorization_pending:
                    commitments.append(event.sequence)
                authorization_pending = False
    return TemporalFindings(tuple(disclosures), tuple(commitments))
