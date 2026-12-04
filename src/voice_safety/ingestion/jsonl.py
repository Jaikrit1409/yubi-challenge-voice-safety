"""Bounded streaming reader for UTF-8 transcript JSONL."""

import json
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from typing import BinaryIO
from uuid import UUID

from pydantic import ValidationError

from voice_safety.schemas import CallTranscript

DEFAULT_MAX_RECORD_BYTES = 1024 * 1024
_DRAIN_CHUNK_BYTES = 64 * 1024


class ValidationMode(StrEnum):
    STRICT = "strict"
    TOLERANT = "tolerant"


class ErrorCode(StrEnum):
    OVERSIZED_RECORD = "oversized_record"
    INVALID_ENCODING = "invalid_encoding"
    MALFORMED_JSON = "malformed_json"
    INVALID_SCHEMA = "invalid_schema"
    DUPLICATE_CALL_ID = "duplicate_call_id"


@dataclass(frozen=True)
class RecordError:
    line_number: int
    code: ErrorCode


@dataclass(frozen=True)
class ValidRecord:
    line_number: int
    transcript: CallTranscript


class IngestionError(ValueError):
    def __init__(self, error: RecordError) -> None:
        self.error = error
        super().__init__(f"line {error.line_number}: {error.code.value}")


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object member")
        result[key] = value
    return result


def _reject_constant(_: str) -> None:
    raise ValueError("nonstandard JSON constant")


def _parse_record(raw: bytes, line_number: int, seen: set[UUID]) -> ValidRecord | RecordError:
    try:
        decoded = raw.decode("utf-8")
    except UnicodeDecodeError:
        return RecordError(line_number, ErrorCode.INVALID_ENCODING)

    try:
        payload = json.loads(decoded, object_pairs_hook=_unique_object, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        return RecordError(line_number, ErrorCode.MALFORMED_JSON)

    try:
        transcript = CallTranscript.model_validate(payload)
    except ValidationError:
        return RecordError(line_number, ErrorCode.INVALID_SCHEMA)

    if transcript.call_id in seen:
        return RecordError(line_number, ErrorCode.DUPLICATE_CALL_ID)
    seen.add(transcript.call_id)
    return ValidRecord(line_number, transcript)


def read_transcripts(
    stream: BinaryIO,
    *,
    mode: ValidationMode = ValidationMode.STRICT,
    max_record_bytes: int = DEFAULT_MAX_RECORD_BYTES,
) -> Iterator[ValidRecord | RecordError]:
    """Yield one outcome per line, counting the line terminator toward the byte limit."""
    if max_record_bytes < 1:
        raise ValueError("max_record_bytes must be positive")
    mode = ValidationMode(mode)
    seen: set[UUID] = set()
    line_number = 0

    while raw := stream.readline(max_record_bytes + 1):
        line_number += 1
        if len(raw) > max_record_bytes:
            if mode is ValidationMode.TOLERANT:
                while raw and not raw.endswith(b"\n"):
                    raw = stream.readline(_DRAIN_CHUNK_BYTES)
            record = RecordError(line_number, ErrorCode.OVERSIZED_RECORD)
        else:
            record = _parse_record(raw, line_number, seen)

        if isinstance(record, RecordError) and mode is ValidationMode.STRICT:
            raise IngestionError(record)
        yield record
