"""Deterministic per-call evaluation and safe aggregation."""

from datetime import datetime
from enum import StrEnum
from uuid import UUID, uuid5

from voice_safety.policies.config import REQUIRED_EVALUATORS, PolicyConfig, QualityRule
from voice_safety.policies.normalization import contains, parse_text
from voice_safety.policies.registry import REGISTRY
from voice_safety.policies.rules import EvaluationContext, EventTrust, ReviewCode, RuleEvaluation
from voice_safety.schemas import SCHEMA_VERSION, AuditResult, AuditStatus, CallTranscript, PolicyViolation
from voice_safety.schemas.transcript import SchemaModel
from voice_safety.semantic.inference import evaluate_semantics
from voice_safety.semantic.types import DEFAULT_THRESHOLD, SemanticCoverage, SemanticEvidence, SemanticModel


class Coverage(StrEnum):
    PARTIAL = "partial"
    COMPLETE = "complete"


_COVERAGE_GAPS = frozenset((
    ReviewCode.MISSING_RULE,
    ReviewCode.DISABLED_RULE,
    ReviewCode.DEFERRED_RULE,
    ReviewCode.EVALUATOR_ERROR,
    ReviewCode.UNVERIFIED_EVENTS,
    ReviewCode.INCOMPLETE_EVENTS,
    ReviewCode.TEXT_LIMIT,
    ReviewCode.MISSING_AGENT_TURN,
    ReviewCode.SEMANTIC_INCOMPLETE,
    ReviewCode.SEMANTIC_ERROR,
))
_SEMANTIC_RULE = "semantic_risk_detection"


class ReviewReason(SchemaModel):
    rule_id: str
    code: ReviewCode
    evidence_sequence: int | None = None


class FindingProvenance(SchemaModel):
    violation_id: UUID
    evaluator: str
    explanation: str


class AuditRecord(SchemaModel):
    result: AuditResult
    policy_version: str
    event_trust: EventTrust
    coverage: Coverage
    finding_provenance: tuple[FindingProvenance, ...]
    review_reasons: tuple[ReviewReason, ...]
    semantic_coverage: SemanticCoverage = SemanticCoverage.DISABLED
    semantic_model_id: str | None = None
    semantic_threshold: float | None = None
    semantic_evidence: tuple[SemanticEvidence, ...] = ()


def _check_evidence(evaluation: RuleEvaluation, last_sequence: int) -> None:
    for sequence in evaluation.violations:
        if type(sequence) is not int or not 1 <= sequence <= last_sequence:
            raise ValueError("invalid finding position")
    for review in evaluation.reviews:
        if not isinstance(review.code, ReviewCode):
            raise ValueError("invalid review code")
        sequence = review.sequence
        if sequence is not None and (type(sequence) is not int or not 1 <= sequence <= last_sequence):
            raise ValueError("invalid review position")


class PolicyEngine:
    def __init__(
        self,
        config: PolicyConfig,
        *,
        semantic_model: SemanticModel | None = None,
        require_semantic: bool = False,
        semantic_threshold: float = DEFAULT_THRESHOLD,
    ) -> None:
        if not 0 < semantic_threshold <= 1:
            raise ValueError("semantic threshold must be in (0, 1]")
        self._config = config
        self._semantic_model = semantic_model
        self._require_semantic = require_semantic or semantic_model is not None
        self._semantic_threshold = semantic_threshold
        self._compiled = tuple(
            (rule, REGISTRY[rule.evaluator]) for rule in sorted(config.rules, key=lambda item: item.id)
        )
        self._missing = tuple(sorted(set(REQUIRED_EVALUATORS) - {rule.id for rule in config.rules}))
        self._quality_markers = next(
            (
                rule.parameters.markers for rule in config.rules
                if isinstance(rule, QualityRule) and rule.enabled
                and rule.id == "ambiguous_or_insufficient_evidence"
            ),
            (),
        )

    def audit(
        self,
        transcript: CallTranscript,
        *,
        event_trust: EventTrust = EventTrust.UNVERIFIED,
        audited_at: datetime | None = None,
    ) -> AuditRecord:
        trust = EventTrust(event_trust)
        text = tuple(parse_text(turn.text) for turn in transcript.turns)
        unclear = frozenset(
            turn.sequence for turn, parsed in zip(transcript.turns, text, strict=True)
            if parsed.unfinished_quote or contains(parsed.words, self._quality_markers)
        )
        context = EvaluationContext(transcript, text, trust, unclear)
        reasons = {(rule_id, ReviewCode.MISSING_RULE, None) for rule_id in self._missing}
        findings: list[tuple[PolicyViolation, FindingProvenance]] = []
        last_sequence = len(transcript.turns) + len(transcript.events)

        for rule, evaluator in self._compiled:
            if not rule.enabled:
                reasons.add((rule.id, ReviewCode.DISABLED_RULE, None))
                continue
            try:
                evaluated = evaluator(rule, context)
                _check_evidence(evaluated, last_sequence)
            except Exception:
                # Diagnostics intentionally omit exception text and call content.
                reasons.add((rule.id, ReviewCode.EVALUATOR_ERROR, None))
                continue

            reasons.update((rule.id, review.code, review.sequence) for review in evaluated.reviews)
            if evaluated.violations:
                positions = tuple(sorted(set(evaluated.violations)))
                evidence_key = ",".join(str(position) for position in positions)
                violation_id = uuid5(
                    transcript.call_id, f"{self._config.policy_version}/{rule.id}/{evidence_key}"
                )
                findings.append((
                    PolicyViolation(
                        violation_id=violation_id,
                        rule_id=rule.id,
                        severity=rule.severity,
                        evidence_sequences=positions,
                    ),
                    FindingProvenance(
                        violation_id=violation_id,
                        evaluator=rule.evaluator,
                        explanation=rule.description,
                    ),
                ))

        semantic_coverage = SemanticCoverage.DISABLED
        semantic_evidence = ()
        semantic_model_id = None
        if self._require_semantic:
            model = self._semantic_model
            try:
                if model is None:
                    raise ValueError("required semantic model unavailable")
                semantic_model_id = model.model_id
                semantic_evidence, skipped = evaluate_semantics(transcript, model)
            except Exception:
                semantic_coverage = SemanticCoverage.FAILED
                reasons.add((_SEMANTIC_RULE, ReviewCode.SEMANTIC_ERROR, None))
            else:
                semantic_coverage = SemanticCoverage.COMPLETE
                if skipped or not semantic_evidence:
                    semantic_coverage = SemanticCoverage.PARTIAL
                    reasons.update(
                        (_SEMANTIC_RULE, ReviewCode.SEMANTIC_INCOMPLETE, sequence)
                        for sequence in skipped or (None,)
                    )
                reasons.update(
                    (_SEMANTIC_RULE, ReviewCode.SEMANTIC_RISK, item.agent_sequence)
                    for item in semantic_evidence if item.scores.exceeds(self._semantic_threshold)
                )

        findings.sort(key=lambda item: (item[0].evidence_sequences[0], item[0].rule_id))
        status = AuditStatus.PASS
        if findings:
            status = AuditStatus.FAIL
        elif reasons:
            status = AuditStatus.NEEDS_REVIEW
        return AuditRecord(
            result=AuditResult(
                schema_version=SCHEMA_VERSION,
                call_id=transcript.call_id,
                audited_at=transcript.ended_at if audited_at is None else audited_at,
                status=status,
                violations=tuple(finding for finding, _ in findings),
            ),
            policy_version=self._config.policy_version,
            event_trust=trust,
            coverage=Coverage.PARTIAL if any(code in _COVERAGE_GAPS for _, code, _ in reasons) else Coverage.COMPLETE,
            finding_provenance=tuple(provenance for _, provenance in findings),
            review_reasons=tuple(
                ReviewReason(rule_id=rule_id, code=code, evidence_sequence=sequence)
                for rule_id, code, sequence in sorted(reasons, key=lambda item: (item[0], item[1], item[2] or 0))
            ),
            semantic_coverage=semantic_coverage,
            semantic_model_id=semantic_model_id,
            semantic_threshold=self._semantic_threshold if self._require_semantic else None,
            semantic_evidence=semantic_evidence,
        )
