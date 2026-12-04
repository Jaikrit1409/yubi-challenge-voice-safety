"""Stream transcript records into audit JSONL without retaining per-call results."""

import json
from contextlib import closing
from dataclasses import asdict, dataclass
from typing import BinaryIO, TextIO

from voice_safety.ingestion.jsonl import (
    DEFAULT_MAX_RECORD_BYTES,
    IngestionError,
    RecordError,
    ValidationMode,
    ValidRecord,
    read_transcripts,
)
from voice_safety.pipeline.concurrent import Concurrency, ordered_parallel_audits
from voice_safety.policies.engine import Coverage, PolicyEngine
from voice_safety.policies.rules import EventTrust, ReviewCode
from voice_safety.schemas import AuditStatus


@dataclass
class AuditSummary:
    passed: int = 0
    failed: int = 0
    needs_review: int = 0
    partial_coverage: int = 0
    invalid_records: int = 0
    evaluator_errors: int = 0
    completed: bool = True

    def as_dict(self) -> dict[str, int | bool]:
        return {**asdict(self), "audited": self.passed + self.failed + self.needs_review}

    @property
    def exit_code(self) -> int:
        if self.evaluator_errors:
            return 4
        return 1 if self.invalid_records else 0


def emit_error(diagnostics: TextIO, code: str, **fields: int | str) -> None:
    print(json.dumps({"code": code, **fields}), file=diagnostics)


def audit_stream(
    source: BinaryIO,
    output: TextIO,
    diagnostics: TextIO,
    *,
    engine: PolicyEngine | None = None,
    concurrency: Concurrency | None = None,
    mode: ValidationMode = ValidationMode.STRICT,
    max_record_bytes: int = DEFAULT_MAX_RECORD_BYTES,
    trust: EventTrust = EventTrust.UNVERIFIED,
) -> AuditSummary:
    if (engine is None) == (concurrency is None):
        raise ValueError("provide exactly one of engine and concurrency")
    records = read_transcripts(source, mode=mode, max_record_bytes=max_record_bytes)
    if engine is not None:
        outcomes = (
            (record, engine.audit(record.transcript, event_trust=trust) if isinstance(record, ValidRecord) else None)
            for record in records
        )
    else:
        assert concurrency is not None
        outcomes = ordered_parallel_audits(records, concurrency, trust)

    summary = AuditSummary()
    try:
        with closing(outcomes):
            for record, audit in outcomes:
                if isinstance(record, RecordError):
                    summary.invalid_records += 1
                    emit_error(diagnostics, record.code, line_number=record.line_number)
                    continue
                assert audit is not None
                output.write(audit.model_dump_json() + "\n")
                match audit.result.status:
                    case AuditStatus.PASS:
                        summary.passed += 1
                    case AuditStatus.FAIL:
                        summary.failed += 1
                    case AuditStatus.NEEDS_REVIEW:
                        summary.needs_review += 1
                summary.partial_coverage += audit.coverage is Coverage.PARTIAL
                for reason in audit.review_reasons:
                    if reason.code in (ReviewCode.EVALUATOR_ERROR, ReviewCode.SEMANTIC_ERROR, ReviewCode.WORKER_ERROR):
                        summary.evaluator_errors += 1
                        emit_error(
                            diagnostics, reason.code, line_number=record.line_number, rule_id=reason.rule_id
                        )
    except IngestionError as exc:
        summary.completed = False
        summary.invalid_records += 1
        emit_error(diagnostics, exc.error.code, line_number=exc.error.line_number)
    return summary
