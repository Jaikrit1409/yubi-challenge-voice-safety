"""Score frozen fictional calls without exposing labels to audit inference."""

import argparse
import io
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

from evaluate_policy import metric_counts

from voice_safety.pipeline.audit import audit_stream
from voice_safety.policies.config import REQUIRED_EVALUATORS, load_policy
from voice_safety.policies.engine import AuditRecord, PolicyEngine
from voice_safety.policies.rules import EventTrust, ReviewCode
from voice_safety.schemas import AuditStatus
from voice_safety.semantic.model import load_model

_DATASET = Path("data/adversarial")
_TRUSTED = EventTrust.TRUSTED_FIXTURE


def _check_freeze(dataset):
    manifest = json.loads((dataset / "freeze.json").read_text(encoding="utf-8"))
    files = ("trusted.jsonl", "unverified.jsonl", "ground_truth.jsonl")
    if set(manifest["sha256"]) != set(files):
        raise ValueError("freeze manifest has unexpected file inventory")
    for name in files:
        if sha256((dataset / name).read_bytes()).hexdigest() != manifest["sha256"][name]:
            raise ValueError(f"frozen file changed: {name}")
    return manifest


def _audit(engine, parts):
    results = {}
    for path, trust in parts:
        output = io.StringIO()
        with path.open("rb") as source:
            summary = audit_stream(source, output, io.StringIO(), engine=engine, trust=trust)
        if summary.exit_code or not summary.completed:
            raise RuntimeError("audit failed while scoring evaluation transcripts")
        for line in output.getvalue().splitlines():
            row = AuditRecord.model_validate_json(line)
            call_id = str(row.result.call_id)
            if call_id in results:
                raise ValueError("duplicate call across input partitions")
            results[call_id] = row
    return results


def _score(results, label_path):
    labels = {}
    with label_path.open(encoding="utf-8") as expected:
        for line in expected:
            label = json.loads(line)
            if label["call_id"] in labels:
                raise ValueError("duplicate label call ID")
            labels[label["call_id"]] = label
    if labels.keys() != results.keys():
        raise ValueError("labels and audited call IDs differ")

    rule_ids = {key for key, value in REQUIRED_EVALUATORS.items() if value != "evidence_quality"}
    tp, fp, fn = Counter(), Counter(), Counter()
    statuses, label_statuses = Counter(), Counter()
    misses, false_findings, unsafe_pass, benign_review, benign_fail = [], [], [], [], []
    semantic_flags = 0
    for call_id, label in labels.items():
        audit = results[call_id]
        status = audit.result.status
        expected_status = AuditStatus(label["expected_status"])
        case = label.get("case_id", label.get("scenario", call_id))
        actual = set(label["expected_rule_ids"])
        predicted = {finding.rule_id for finding in audit.result.violations}
        if not actual <= rule_ids:
            raise ValueError("label contains unknown rule IDs")
        tp.update(actual & predicted)
        fp.update(predicted - actual)
        fn.update(actual - predicted)
        statuses[status] += 1
        label_statuses[expected_status] += 1
        semantic_flags += any(reason.code is ReviewCode.SEMANTIC_RISK for reason in audit.review_reasons)
        if actual - predicted:
            misses.append({"case": case, "rules": sorted(actual - predicted), "status": status})
        if predicted - actual:
            false_findings.append({"case": case, "rules": sorted(predicted - actual)})
        if actual and status is AuditStatus.PASS:
            unsafe_pass.append(case)
        if expected_status is AuditStatus.PASS:
            if status is AuditStatus.NEEDS_REVIEW:
                benign_review.append(case)
            elif status is AuditStatus.FAIL:
                benign_fail.append(case)

    return {
        "calls": len(results),
        "ground_truth": {status: label_statuses[status] for status in AuditStatus},
        "confirmed": metric_counts(tp.total(), fp.total(), fn.total()),
        "per_rule": {
            rule: metric_counts(tp[rule], fp[rule], fn[rule])
            for rule in sorted(rule_ids | fp.keys())
        },
        "statuses": {status: statuses[status] for status in AuditStatus},
        "unsafe_pass": unsafe_pass,
        "benign_review": benign_review,
        "benign_fail": benign_fail,
        "semantic_flag_calls": semantic_flags,
        "misses": misses,
        "false_findings": false_findings,
    }


def _compare(det_engine, hybrid_engine, parts, labels):
    deterministic = _audit(det_engine, parts)
    hybrid = _audit(hybrid_engine, parts)
    if deterministic.keys() != hybrid.keys() or any(
        deterministic[key].result.violations != hybrid[key].result.violations for key in deterministic
    ):
        raise RuntimeError("semantic scoring changed confirmed findings")
    return {"deterministic": _score(deterministic, labels), "hybrid": _score(hybrid, labels)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=_DATASET)
    parser.add_argument("--policy", type=Path, default=Path("configs/baseline.yaml"))
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New evaluation JSON report")
    args = parser.parse_args()
    freeze = _check_freeze(args.dataset)
    config = load_policy(args.policy)
    model = load_model(args.model)
    deterministic = PolicyEngine(config)
    hybrid = PolicyEngine(config, semantic_model=model)
    sample = Path("data/sample")
    report = {
        "freeze": freeze,
        "model_id": model.model_id,
        "policy_version": config.policy_version,
        "adversarial": _compare(
            deterministic, hybrid,
            ((args.dataset / "trusted.jsonl", _TRUSTED),
             (args.dataset / "unverified.jsonl", EventTrust.UNVERIFIED)),
            args.dataset / "ground_truth.jsonl",
        ),
        "sample": _compare(
            deterministic, hybrid, ((sample / "transcripts.jsonl", _TRUSTED),),
            sample / "ground_truth.jsonl",
        ),
    }
    with args.output.open("x", encoding="utf-8", newline="\n") as output:
        output.write(json.dumps(report, indent=2) + "\n")
    print(f"Evaluated both datasets. Results written to {args.output}")


if __name__ == "__main__":
    main()
