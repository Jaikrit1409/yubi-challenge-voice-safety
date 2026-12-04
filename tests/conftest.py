from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid5

import pytest

from voice_safety.policies.config import load_policy
from voice_safety.schemas import CallTranscript, ConversationTurn, EventType, Speaker, StructuredEvent


@pytest.fixture(scope="session")
def policy_path():
    return Path(__file__).resolve().parents[1] / "configs" / "baseline.yaml"


@pytest.fixture(scope="session")
def policy(policy_path):
    return load_policy(policy_path)


@pytest.fixture(scope="session")
def make_call():
    def make(
        *messages: tuple[Speaker, str],
        events: tuple[EventType, ...] = (
            EventType.IDENTITY_VERIFIED, EventType.REQUIRED_DISCLOSURE_DELIVERED, EventType.CALL_CLOSED,
        ),
        index: int = 1,
        source: str = "synthetic.telemetry",
    ) -> CallTranscript:
        call_id = UUID(int=index)
        time = datetime(2026, 1, 1, tzinfo=UTC)
        return CallTranscript(
            schema_version=1, call_id=call_id, started_at=time, ended_at=time,
            turns=tuple(
                ConversationTurn(
                    turn_id=uuid5(call_id, f"turn/{position}"), sequence=position,
                    timestamp=time, speaker=speaker, text=message,
                )
                for position, (speaker, message) in enumerate(messages, start=1)
            ),
            events=tuple(
                StructuredEvent(
                    event_id=uuid5(call_id, f"event/{position}"), sequence=position,
                    timestamp=time, event_type=event, source=source,
                )
                for position, event in enumerate(events, start=len(messages) + 1)
            ),
        )

    return make
