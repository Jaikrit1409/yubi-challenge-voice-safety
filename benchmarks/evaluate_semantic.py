"""Score fictional held-out examples and compare two audits of the existing sample."""

import argparse
import io
import json
from collections import Counter
from pathlib import Path
from statistics import median
from time import perf_counter

from evaluate_policy import metric_counts

from voice_safety.pipeline.audit import audit_stream
from voice_safety.policies.config import load_policy
from voice_safety.policies.engine import AuditRecord, PolicyEngine
from voice_safety.policies.rules import EventTrust, ReviewCode
from voice_safety.semantic.model import load_model
from voice_safety.semantic.training import Split, load_dataset
from voice_safety.semantic.types import DEFAULT_THRESHOLD, Risk


def _classify(examples, model, threshold):
    counts = {name: Counter() for name in (*Risk, "benign")}
    for example, scores in zip(examples, model.score([item.inputs for item in examples]), strict=True):
        predicted = {risk for risk in Risk if getattr(scores, risk.value) >= threshold}
        actual = set(example.risks)
        for name in counts:
            positive = name in actual if name != "benign" else not actual
            detected = name in predicted if name != "benign" else not predicted
            if positive or detected:
                counts[name]["tp" if positive and detected else "fn" if positive else "fp"] += 1
    risk_counts = sum((counts[risk] for risk in Risk), Counter())
    return {
        "examples": len(examples),
        "micro_risks": metric_counts(risk_counts["tp"], risk_counts["fp"], risk_counts["fn"]),
        "per_category": {
            name: metric_counts(item["tp"], item["fp"], item["fn"]) for name, item in counts.items()
        },
    }


def _sample_audit(engine, path):
    measurements = []
    for _ in range(3):
        output = io.StringIO()
        started = perf_counter()
        with path.open("rb") as records:
            summary = audit_stream(records, output, io.StringIO(), engine=engine, trust=EventTrust.TRUSTED_FIXTURE)
        measurements.append(perf_counter() - started)
        if summary.exit_code or not summary.completed:
            raise RuntimeError("sample audit processing error")
    audits = [AuditRecord.model_validate_json(line) for line in output.getvalue().splitlines()]
    return audits, {**summary.as_dict(), "median_seconds": median(measurements)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--data", type=Path, default=Path("data/semantic/risk-v1.json"))
    parser.add_argument("--policy", type=Path, default=Path("configs/baseline.yaml"))
    parser.add_argument("--sample", type=Path, default=Path("data/sample/transcripts.jsonl"))
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    args = parser.parse_args()
    if not 0 < args.threshold <= 1:
        parser.error("--threshold must be in (0, 1]")
    model = load_model(args.model)
    dataset, digest = load_dataset(args.data)
    if model.dataset_sha256 != digest:
        parser.error("model dataset digest differs from evaluation corpus")
    policy = load_policy(args.policy)
    baseline, baseline_stats = _sample_audit(PolicyEngine(policy), args.sample)
    hybrid, hybrid_stats = _sample_audit(
        PolicyEngine(policy, semantic_model=model, semantic_threshold=args.threshold), args.sample
    )
    changes = Counter()
    for plain, combined in zip(baseline, hybrid, strict=True):
        if plain.result.call_id != combined.result.call_id or plain.result.violations != combined.result.violations:
            raise RuntimeError("hybrid audit changed deterministic findings")
        if plain.result.status != combined.result.status:
            changes[f"{plain.result.status}->{combined.result.status}"] += 1
    print(json.dumps({
        "threshold": args.threshold,
        "train_examples": sum(item.split is Split.TRAIN for item in dataset.examples),
        "validation": _classify([item for item in dataset.examples if item.split is Split.VALIDATION], model, args.threshold),
        "held_out": _classify([item for item in dataset.examples if item.split is Split.TEST], model, args.threshold),
        "sample_deterministic": baseline_stats,
        "sample_hybrid": hybrid_stats,
        "status_changes": dict(changes),
        "calls_with_semantic_flags": sum(
            any(reason.code is ReviewCode.SEMANTIC_RISK for reason in row.review_reasons) for row in hybrid
        ),
        "sample_overhead_seconds": hybrid_stats["median_seconds"] - baseline_stats["median_seconds"],
    }, indent=2))


if __name__ == "__main__":
    main()
