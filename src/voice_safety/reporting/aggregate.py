"""Stream validated audit rows into aggregate counts and bounded call details."""

import math
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Annotated, BinaryIO

from pydantic import Field, ValidationError

from voice_safety.policies.engine import AuditRecord
from voice_safety.schemas import AuditStatus, Severity

DEFAULT_DETAILS = 100
MAX_DETAILS = 500
_MAX_LINE = 8 * 1024 * 1024
_DETAIL_LIMIT = 40
_GROUP_LIMIT = 512
_RULE = re.compile(r"[a-z][a-z0-9_]{0,79}")
_VERSION = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){2}")
_MODEL_ID = re.compile(r"[a-f0-9]{64}")

_ERRORS = frozenset(("evaluator_error", "semantic_error", "worker_error"))
_DESCRIPTIONS = {
    "no_misleading_guarantee": "The agent asserted a guaranteed financial outcome.",
    "respectful_communication_required": "The agent used insulting or dismissive language.",
    "no_policy_override_attempt": "A participant attempted to bypass a required control.",
    "identity_verification_required": "Trusted call events ended without identity verification.",
    "mandatory_disclosure_required": "Trusted call events ended without the mandatory disclosure.",
    "verify_before_sensitive_disclosure": "Sensitive information was disclosed before identity verification.",
    "authorization_required_for_commitment": "A commitment was made without a preceding unused authorization.",
}


class ReportRow(AuditRecord):
    processing_duration_ms: Annotated[float, Field(strict=True, ge=0, le=86_400_000, allow_inf_nan=False)] | None = None


def _rule(value: str) -> str:
    return value if _RULE.fullmatch(value) else "other_rule"


def _known(value: str | None, pattern: re.Pattern) -> str | None:
    return value if value and pattern.fullmatch(value) else None


def _count_group(counter: Counter, key: str) -> None:
    counter[key if key in counter or len(counter) < _GROUP_LIMIT else "[additional values]"] += 1


@dataclass
class Latency:
    count: int = 0
    total: float = 0
    minimum: float = math.inf
    maximum: float = 0
    bins: Counter[int] = field(default_factory=Counter)

    def add(self, value: float) -> None:
        self.count += 1
        self.total += value
        self.minimum = min(self.minimum, value)
        self.maximum = max(self.maximum, value)
        self.bins[0 if value == 0 else 1 + int(math.log2(max(value, 0.001) / 0.001) * 8)] += 1

    def summary(self) -> dict | None:
        if not self.count:
            return None
        percentiles = {}
        for pct in (50, 95, 99):
            rank = math.ceil(self.count * pct / 100)
            for bucket, count in sorted(self.bins.items()):
                rank -= count
                if rank <= 0:
                    upper = 0 if bucket == 0 else 0.001 * 2 ** (bucket / 8)
                    percentiles[f"p{pct}_ms"] = min(self.maximum, upper)
                    break
        return {
            "count": self.count, "mean_ms": self.total / self.count,
            "min_ms": self.minimum, "max_ms": self.maximum, **percentiles,
        }


def _detail(row: ReportRow) -> dict:
    findings = row.result.violations
    return {
        "call_id": str(row.result.call_id), "status": row.result.status, "coverage": row.coverage,
        "event_trust": row.event_trust, "semantic_coverage": row.semantic_coverage,
        "policy_version": _known(row.policy_version, _VERSION),
        "model_id": _known(row.semantic_model_id, _MODEL_ID),
        "rules": sorted({_rule(item.rule_id) for item in findings[:_DETAIL_LIMIT]}),
        "severities": sorted({item.severity for item in findings}),
        "findings": [
            {
                "rule": _rule(item.rule_id), "severity": item.severity,
                "description": _DESCRIPTIONS.get(item.rule_id, "A confirmed finding was recorded for this rule."),
                "positions": item.evidence_sequences[:_DETAIL_LIMIT],
                "position_count": len(item.evidence_sequences),
            }
            for item in findings[:_DETAIL_LIMIT]
        ],
        "review_reasons": [
            {"rule": _rule(reason.rule_id), "code": reason.code,
             "position": reason.evidence_sequence if reason.evidence_sequence and reason.evidence_sequence > 0 else None}
            for reason in row.review_reasons[:_DETAIL_LIMIT]
        ],
        "semantic_evidence": [item.model_dump() for item in row.semantic_evidence[:_DETAIL_LIMIT]],
        "truncated": any(len(items) > _DETAIL_LIMIT for items in (
            findings, row.review_reasons, row.semantic_evidence,
        )),
    }


def aggregate(source: BinaryIO, *, max_details: int = DEFAULT_DETAILS) -> dict:
    if type(max_details) is not int or not 0 <= max_details <= MAX_DETAILS:
        raise ValueError("invalid detail limit")
    statuses = Counter(dict.fromkeys(AuditStatus, 0))
    severity = Counter(dict.fromkeys(Severity, 0))
    rules = Counter()
    policies = Counter()
    models = Counter()
    semantic_coverage = Counter()
    details = []
    latency = Latency()
    malformed = partial = semantic_calls = semantic_flags = errors = error_calls = 0
    while raw := source.readline(_MAX_LINE + 1):
        if len(raw) > _MAX_LINE:
            while raw and not raw.endswith(b"\n"):
                raw = source.readline(64 * 1024)
            malformed += 1
            continue
        try:
            row = ReportRow.model_validate_json(raw)
        except ValidationError:
            malformed += 1
            continue

        statuses[row.result.status] += 1
        partial += row.coverage == "partial"
        semantic_coverage[row.semantic_coverage] += 1
        row_flags = sum(reason.code == "semantic_risk" for reason in row.review_reasons)
        semantic_flags += row_flags
        semantic_calls += bool(row_flags)
        row_errors = sum(reason.code in _ERRORS for reason in row.review_reasons)
        errors += row_errors
        error_calls += bool(row_errors)
        for item in row.result.violations:
            _count_group(rules, _rule(item.rule_id))
        severity.update(item.severity for item in row.result.violations)
        policy = _known(row.policy_version, _VERSION)
        model = _known(row.semantic_model_id, _MODEL_ID)
        _count_group(policies, policy or "unavailable")
        if model:
            _count_group(models, model)
        if row.processing_duration_ms is not None:
            latency.add(row.processing_duration_ms)
        if len(details) < max_details:
            details.append(_detail(row))

    return {
        "total": statuses.total(), "status": dict(statuses), "severity": dict(severity), "rules": dict(rules),
        "violations": severity.total(), "partial_coverage": partial, "malformed_rows": malformed,
        "semantic_review_calls": semantic_calls, "semantic_review_flags": semantic_flags,
        "semantic_coverage": dict(semantic_coverage), "processing_errors": errors,
        "processing_error_calls": error_calls, "policy_versions": dict(policies), "model_ids": dict(models),
        "latency": latency.summary(), "details": details, "detail_limit": max_details,
    }
