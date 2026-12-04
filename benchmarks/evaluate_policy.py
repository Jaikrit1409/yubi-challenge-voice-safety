"""Measure baseline auditing and score separate synthetic labels by (call, rule)."""

import argparse
import json
import math
import os
import platform
import statistics
import tempfile
from collections import Counter
from pathlib import Path
from time import perf_counter, perf_counter_ns

from voice_safety.ingestion.jsonl import ValidRecord, read_transcripts
from voice_safety.pipeline.audit import audit_stream
from voice_safety.policies.config import REQUIRED_EVALUATORS, load_policy
from voice_safety.policies.engine import AuditRecord, PolicyEngine
from voice_safety.policies.rules import EventTrust, ReviewCode
from voice_safety.schemas import AuditStatus
from voice_safety.synthetic import GroundTruth, write_dataset

_FIXTURE_TRUST = EventTrust.TRUSTED_FIXTURE


def metric_counts(tp: int, fp: int, fn: int) -> dict[str, int | float | None]:
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "f1": 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else None,
    }


def _score(path: Path, labels: Path, coverage: dict[str, str]) -> dict:
    tp: Counter[str] = Counter()
    fp: Counter[str] = Counter()
    fn: Counter[str] = Counter()
    review_calls: Counter[str] = Counter()
    statuses: Counter[str] = Counter()
    ambiguous_labeled = ambiguous_flagged = 0
    with path.open(encoding="utf-8") as audits, labels.open(encoding="utf-8") as expected:
        for raw_audit, raw_label in zip(audits, expected, strict=True):
            audit = AuditRecord.model_validate_json(raw_audit)
            label = GroundTruth.model_validate_json(raw_label)
            if label.call_id != audit.result.call_id:
                raise ValueError("audit and label call IDs differ")
            observed = {item.rule_id for item in audit.result.violations}
            actual = set(label.expected_rule_ids)
            tp.update(observed & actual)
            fp.update(observed - actual)
            fn.update(actual - observed)
            statuses[audit.result.status.value] += 1
            codes = {reason.code for reason in audit.review_reasons}
            review_calls.update(code.value for code in codes)
            if label.expected_status is AuditStatus.NEEDS_REVIEW:
                ambiguous_labeled += 1
                ambiguous_flagged += ReviewCode.UNCLEAR_TEXT in codes

    violation_rules = {
        rule_id for rule_id, evaluator in REQUIRED_EVALUATORS.items() if evaluator != "evidence_quality"
    }
    rule_ids = sorted(violation_rules | tp.keys() | fp.keys() | fn.keys())
    implemented = [rule_id for rule_id in rule_ids if coverage.get(rule_id) == "implemented"]
    return {
        "implemented_rules": metric_counts(
            sum(tp[rule] for rule in implemented), sum(fp[rule] for rule in implemented),
            sum(fn[rule] for rule in implemented),
        ),
        "full_policy": metric_counts(tp.total(), fp.total(), fn.total()),
        "per_rule": {
            rule: {"coverage": coverage.get(rule, "unexpected"), **metric_counts(tp[rule], fp[rule], fn[rule])}
            for rule in rule_ids
        },
        "evidence_quality": {
            "coverage": coverage["ambiguous_or_insufficient_evidence"],
            "ambiguous_labels": ambiguous_labeled,
            "ambiguous_with_unclear_text": ambiguous_flagged,
        },
        "statuses": {status.value: statuses[status.value] for status in AuditStatus},
        "calls_by_review_code": dict(sorted(review_calls.items())),
    }


def _audit_latency(path: Path, engine: PolicyEngine) -> dict[str, float]:
    samples = []
    with path.open("rb") as source:
        for record in read_transcripts(source):
            if not isinstance(record, ValidRecord):
                raise ValueError("invalid transcript")
            started = perf_counter_ns()
            engine.audit(record.transcript, event_trust=_FIXTURE_TRUST)
            samples.append(perf_counter_ns() - started)
    samples.sort()
    if not samples:
        raise ValueError("empty dataset")
    return {
        f"p{percentile}_ms": samples[math.ceil(len(samples) * percentile / 100) - 1] / 1_000_000
        for percentile in (50, 95, 99)
    }


def _measure(
    transcripts: Path,
    labels: Path,
    output: Path,
    engine: PolicyEngine,
    coverage: dict[str, str],
    runs: int,
) -> dict:
    elapsed = []
    for _ in range(runs):
        started = perf_counter()
        with (
            transcripts.open("rb") as source,
            output.open("w", encoding="utf-8", newline="\n") as audits,
            output.with_suffix(".errors").open("w", encoding="utf-8") as diagnostics,
        ):
            summary = audit_stream(source, audits, diagnostics, engine=engine, trust=_FIXTURE_TRUST)
        elapsed.append(perf_counter() - started)
        if summary.exit_code or not summary.completed:
            raise RuntimeError("benchmark audit encountered a processing error")
    median = statistics.median(elapsed)
    calls = summary.as_dict()["audited"]
    return {
        "summary": summary.as_dict(),
        "transcript_bytes": transcripts.stat().st_size,
        "audit_bytes": output.stat().st_size,
        "elapsed_runs_seconds": elapsed,
        "median_seconds": median,
        "calls_per_second": calls / median,
        "engine_latency": _audit_latency(transcripts, engine),
        **_score(output, labels, coverage),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", type=Path, default=Path("configs/baseline.yaml"))
    parser.add_argument("--sample", type=Path, default=Path("data/sample"))
    parser.add_argument("--large-count", type=int, help="Opt in to a bulk run for Step 8")
    parser.add_argument("--large-seed", type=int, default=314159)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if (args.large_count is not None and args.large_count < 1) or args.runs < 1:
        parser.error("--large-count and --runs must be positive")
    config = load_policy(args.policy)
    coverage = dict.fromkeys(REQUIRED_EVALUATORS, "missing")
    for rule in config.rules:
        coverage[rule.id] = (
            "disabled" if not rule.enabled else "deferred" if rule.evaluator == "deferred" else "implemented"
        )
    engine = PolicyEngine(config)
    with tempfile.TemporaryDirectory(prefix="voice-safety-policy-") as folder:
        root = Path(folder)
        report = {
            "environment": {
                "platform": platform.platform(),
                "machine": platform.machine(),
                "python": platform.python_version(),
                "logical_cpus": os.cpu_count(),
            },
            "policy_version": config.policy_version,
            "runs": args.runs,
            "sample": _measure(
                args.sample / "transcripts.jsonl", args.sample / "ground_truth.jsonl",
                root / "sample-audit.jsonl", engine, coverage, args.runs,
            ),
        }
        if args.large_count is not None:
            big_transcripts = root / "transcripts.jsonl"
            big_labels = root / "ground_truth.jsonl"
            write_dataset(big_transcripts, big_labels, count=args.large_count, seed=args.large_seed)
            report["large_seed"] = args.large_seed
            report["large"] = _measure(
                big_transcripts, big_labels, root / "large-audit.jsonl", engine, coverage, args.runs,
            )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
