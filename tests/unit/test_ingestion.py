import io

import pytest
from hypothesis import given, strategies as st

from voice_safety.ingestion.jsonl import (
    ErrorCode,
    IngestionError,
    RecordError,
    ValidationMode,
    read_transcripts,
)
from voice_safety.synthetic import generate_calls


def _lines():
    return [(call.model_dump_json() + "\n").encode("utf-8") for call, _ in generate_calls(2, seed=22)]


def test_tolerant_reader_reports_every_bad_line_and_continues():
    first, second = _lines()
    data = io.BytesIO(first + b"\xff\n{private\n{}\n" + first + second.rstrip(b"\n"))
    outcomes = list(read_transcripts(data, mode=ValidationMode.TOLERANT))
    assert [record.line_number for record in outcomes] == list(range(1, 7))
    assert [record.code for record in outcomes if isinstance(record, RecordError)] == [
        ErrorCode.INVALID_ENCODING,
        ErrorCode.MALFORMED_JSON,
        ErrorCode.INVALID_SCHEMA,
        ErrorCode.DUPLICATE_CALL_ID,
    ]
    assert outcomes[-1].transcript.call_id != outcomes[0].transcript.call_id


def test_strict_reader_stops_with_sanitized_error():
    first, second = _lines()
    source = io.BytesIO(first + b"{private\n" + second)
    records = read_transcripts(source)
    assert next(records).line_number == 1
    with pytest.raises(IngestionError, match="^line 2: malformed_json$"):
        next(records)
    assert source.read() == second


@pytest.mark.parametrize("line", [b"\n", b'{"a": 1, "a": 2}\n', b'{"a": NaN}\n'])
def test_nonstandard_jsonl(line):
    with pytest.raises(IngestionError, match="malformed_json"):
        next(read_transcripts(io.BytesIO(line)))


def test_record_limit_includes_terminator():
    first, _ = _lines()
    assert next(read_transcripts(io.BytesIO(first), max_record_bytes=len(first))).line_number == 1
    with pytest.raises(IngestionError, match="oversized_record"):
        next(read_transcripts(io.BytesIO(first), max_record_bytes=len(first) - 1))


class BoundedStream(io.BytesIO):
    def read(self, size=-1):
        raise AssertionError("reader must use bounded readline")

    def readline(self, size=-1):
        assert 0 < size <= 64 * 1024
        return super().readline(size)


@given(st.integers(min_value=2049, max_value=150_000))
def test_oversized_line_is_drained_without_consuming_next_record(length):
    first, _ = _lines()
    limit = len(first)
    oversized = b"x" * (length + limit) + b"\r\n"
    stream = BoundedStream(oversized + first)
    records = read_transcripts(stream, mode=ValidationMode.TOLERANT, max_record_bytes=limit)
    assert stream.tell() == 0
    assert next(records) == RecordError(1, ErrorCode.OVERSIZED_RECORD)
    assert stream.tell() == len(oversized)
    assert next(records).line_number == 2
    assert list(records) == []
