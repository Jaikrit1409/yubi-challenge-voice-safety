"""Bounded, ordered process auditing with spawn-safe worker setup."""

import os
from collections import deque
from collections.abc import Iterator
from concurrent.futures import Future, ProcessPoolExecutor
from contextlib import ExitStack
from dataclasses import dataclass
from itertools import batched
from multiprocessing import get_context

from voice_safety.ingestion.jsonl import IngestionError, RecordError, ValidRecord
from voice_safety.policies.config import PolicyConfig
from voice_safety.policies.engine import AuditRecord, Coverage, PolicyEngine, ReviewReason
from voice_safety.policies.rules import EventTrust, ReviewCode
from voice_safety.schemas import SCHEMA_VERSION, AuditResult, AuditStatus, CallTranscript
from voice_safety.semantic.artifact import ModelArtifact
from voice_safety.semantic.types import DEFAULT_THRESHOLD, SemanticCoverage

DEFAULT_BATCH_SIZE = 16
MAX_BATCH_SIZE = 128
_MAX_PROCESS_WORKERS = 61


def worker_limit() -> int:
    cpu_count = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    return min(_MAX_PROCESS_WORKERS, cpu_count or 1)


@dataclass(frozen=True, slots=True)
class EngineSettings:
    policy: PolicyConfig
    artifact: ModelArtifact | None = None
    require_semantic: bool = False
    semantic_threshold: float = DEFAULT_THRESHOLD

    @property
    def semantic_required(self) -> bool:
        return self.require_semantic or self.artifact is not None

    def build_engine(self) -> tuple[PolicyEngine, bool]:
        model = None
        if self.artifact is not None:
            try:
                from voice_safety.semantic.model import LocalSemanticModel

                model = LocalSemanticModel(self.artifact)
            except (OSError, ImportError, ValueError):
                pass
        return PolicyEngine(
            self.policy, semantic_model=model, require_semantic=self.semantic_required,
            semantic_threshold=self.semantic_threshold,
        ), model is not None


@dataclass(frozen=True, slots=True)
class Concurrency:
    settings: EngineSettings
    workers: int
    batch_size: int = DEFAULT_BATCH_SIZE

    def __post_init__(self) -> None:
        validate_concurrency(self.workers, self.batch_size)
        if self.workers == 1:
            raise ValueError("one worker uses sequential mode")


def validate_concurrency(workers: int, batch_size: int) -> None:
    if type(workers) is not int or not 1 <= workers <= worker_limit():
        raise ValueError(f"workers must be between 1 and {worker_limit()}")
    if type(batch_size) is not int or not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"batch size must be between 1 and {MAX_BATCH_SIZE}")


_worker_engine: PolicyEngine | None = None
_worker_trust = EventTrust.UNVERIFIED


def _initialize_worker(settings: EngineSettings, trust: EventTrust) -> None:
    global _worker_engine, _worker_trust

    # Set child-only limits before importing NumPy or scikit-learn.
    for variable in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "BLIS_NUM_THREADS"):
        os.environ[variable] = "1"
    _worker_trust = trust
    try:
        _worker_engine, _ = settings.build_engine()
    except Exception:
        _worker_engine = None


def _audit_batch(transcripts: tuple[CallTranscript, ...]) -> tuple[AuditRecord | None, ...]:
    engine = _worker_engine
    if engine is None:
        raise RuntimeError("worker engine not initialized")
    outcomes = []
    for transcript in transcripts:
        try:
            outcomes.append(engine.audit(transcript, event_trust=_worker_trust))
        except Exception:
            # Keep the other results and let the parent materialize the failure.
            outcomes.append(None)
    return tuple(outcomes)


def _worker_failure(call: CallTranscript, settings: EngineSettings, trust: EventTrust) -> AuditRecord:
    return AuditRecord(
        result=AuditResult(
            schema_version=SCHEMA_VERSION, call_id=call.call_id, audited_at=call.ended_at,
            status=AuditStatus.NEEDS_REVIEW,
        ),
        policy_version=settings.policy.policy_version, event_trust=trust, coverage=Coverage.PARTIAL,
        finding_provenance=(),
        review_reasons=(ReviewReason(rule_id="audit_worker", code=ReviewCode.WORKER_ERROR),),
        semantic_coverage=SemanticCoverage.FAILED if settings.semantic_required else SemanticCoverage.DISABLED,
        semantic_threshold=settings.semantic_threshold if settings.semantic_required else None,
    )


InputRecord = ValidRecord | RecordError
WindowRecord = InputRecord | IngestionError | OSError
BatchResults = tuple[AuditRecord | None, ...]
PendingBatch = tuple[tuple[WindowRecord, ...], Future[BatchResults] | None]


def _keep_ingested_prefix(records: Iterator[InputRecord]) -> Iterator[WindowRecord]:
    try:
        yield from records
    except (IngestionError, OSError) as error:
        yield error


def _resolve(
    pending: PendingBatch, settings: EngineSettings, trust: EventTrust,
) -> Iterator[tuple[InputRecord, AuditRecord | None]]:
    batch, future = pending
    try:
        results = iter(future.result()) if future is not None else iter(())
    except Exception:
        results = iter(())

    for record in batch:
        if isinstance(record, (IngestionError, OSError)):
            raise record
        if isinstance(record, RecordError):
            yield record, None
            continue
        result = next(results, None)
        if result is None or result.result.call_id != record.transcript.call_id:
            result = _worker_failure(record.transcript, settings, trust)
        yield record, result


def ordered_parallel_audits(
    records: Iterator[InputRecord], concurrency: Concurrency, trust: EventTrust,
) -> Iterator[tuple[InputRecord, AuditRecord | None]]:
    pending: deque[PendingBatch] = deque()
    with ExitStack() as stack:
        try:
            pool = stack.enter_context(ProcessPoolExecutor(
                max_workers=concurrency.workers, mp_context=get_context("spawn"),
                initializer=_initialize_worker, initargs=(concurrency.settings, trust),
            ))
        except (OSError, RuntimeError):
            pool = None

        for batch in batched(_keep_ingested_prefix(records), concurrency.batch_size):
            transcripts = tuple(record.transcript for record in batch if isinstance(record, ValidRecord))
            future = None
            if transcripts and pool is not None:
                try:
                    future = pool.submit(_audit_batch, transcripts)
                except (OSError, RuntimeError):
                    # A broken pool rejects submissions. Preserve each affected call in the report.
                    pass
            pending.append((batch, future))
            if len(pending) >= concurrency.workers:
                yield from _resolve(pending.popleft(), concurrency.settings, trust)

        while pending:
            yield from _resolve(pending.popleft(), concurrency.settings, trust)
