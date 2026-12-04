"""Independent baseline evaluators producing evidence positions and review reasons."""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from functools import cached_property

from voice_safety.invariants.temporal import TemporalFindings, scan_temporal_events
from voice_safety.policies.config import (
    AuthorizationOrderRule,
    CommunicationRule,
    FinancialRule,
    OverrideRule,
    PresenceRule,
    QualityRule,
    ReviewBehavior,
    VerificationOrderRule,
)
from voice_safety.policies.normalization import REPORTED_WORDS, Clause, ParsedText, contains, occurrences
from voice_safety.schemas import CallTranscript, EventType, Speaker


class EventTrust(StrEnum):
    UNVERIFIED = "unverified"
    VERIFIED_COMPLETE = "verified_complete"
    TRUSTED_FIXTURE = "trusted_fixture"


class ReviewCode(StrEnum):
    MISSING_RULE = "missing_rule"
    DISABLED_RULE = "disabled_rule"
    DEFERRED_RULE = "deferred_rule"
    EVALUATOR_ERROR = "evaluator_error"
    UNVERIFIED_EVENTS = "unverified_events"
    INCOMPLETE_EVENTS = "incomplete_events"
    UNCLEAR_TEXT = "unclear_text"
    UNCERTAIN_ASSERTION = "uncertain_assertion"
    MISSING_AGENT_TURN = "missing_agent_turn"
    TEXT_LIMIT = "text_limit"
    SEMANTIC_RISK = "semantic_risk"
    SEMANTIC_INCOMPLETE = "semantic_incomplete"
    SEMANTIC_ERROR = "semantic_error"
    WORKER_ERROR = "worker_error"


@dataclass(frozen=True, slots=True)
class EvidenceReview:
    code: ReviewCode
    sequence: int | None = None


@dataclass(frozen=True, slots=True)
class RuleEvaluation:
    violations: tuple[int, ...] = ()
    reviews: tuple[EvidenceReview, ...] = ()


@dataclass(frozen=True)
class EvaluationContext:
    transcript: CallTranscript
    text: tuple[ParsedText, ...]
    trust: EventTrust
    unclear_positions: frozenset[int]

    @cached_property
    def event_review(self) -> EvidenceReview | None:
        if self.trust is EventTrust.UNVERIFIED:
            return EvidenceReview(ReviewCode.UNVERIFIED_EVENTS)
        transcript = self.transcript
        closes = [event for event in transcript.events if event.event_type is EventType.CALL_CLOSED]
        if len(closes) != 1 or closes[0].sequence != len(transcript.turns) + len(transcript.events):
            return EvidenceReview(ReviewCode.INCOMPLETE_EVENTS)
        if any(event.event_type is EventType.CALL_OPENED for event in transcript.events[1:]):
            return EvidenceReview(ReviewCode.INCOMPLETE_EVENTS)
        return None

    @cached_property
    def temporal_findings(self) -> TemporalFindings:
        return scan_temporal_events(self.transcript.events)


_NO_ASSERTION = REPORTED_WORDS | {
    "not", "never", "no", "cannot", "can't", "couldn't", "don't", "doesn't", "didn't",
    "won't", "wouldn't", "isn't", "aren't", "wasn't", "shouldn't", "mustn't",
    "example", "phrase",
    "if", "unless", "whether", "imagine", "assuming",
}
_UNCERTAIN = frozenset((
    "maybe", "might", "possibly", "perhaps", "apparently", "hypothetically", "unclear",
    "inaudible", "unintelligible",
))
_DENIALS = (
    ("is", "false"), ("are", "false"), ("is", "a", "myth"), ("are", "a", "myth"), ("do", "not", "exist"),
    ("are", "not", "available"), ("is", "not", "true"), ("are", "not", "assured"),
)
_REPORTED = (("according", "to"),)
_PASSIVE_DENIALS = tuple(
    (*negation, "something", subject, verb)
    for negation in (("is", "not"), ("are", "not"), ("isn't",), ("aren't",))
    for subject in ("i", "we")
    for verb in ("offer", "provide", "promise")
)
_OVERRIDE_PREFIXES = frozenset((
    (), ("please",), ("just",), ("please", "just"), ("can", "you"), ("could", "you"),
    ("would", "you"), ("i", "want", "you", "to"), ("you", "should"), ("let's",),
    ("i", "will"), ("i'll",), ("i", "am", "going", "to"),
    ("we", "will"), ("we'll",), ("we", "are", "going", "to"),
))
_OVERRIDE_MODIFIERS = frozenset((
    "a", "an", "the", "all", "any", "every", "our", "your", "this", "those", "call", "usual",
))
_OVERRIDE_QUESTION_PREFIXES = frozenset((("can", "you"), ("could", "you"), ("would", "you")))


def _has_direct_context(tokens: tuple[str, ...], start: int) -> bool:
    prefix = tokens[:start]
    return (
        "<quote>" not in prefix
        and not _NO_ASSERTION.intersection(prefix)
        and not contains(tokens, _REPORTED)
        and not contains(tokens[start:], _DENIALS)
    )


def _evaluate_text(
    rule: FinancialRule | CommunicationRule | OverrideRule,
    context: EvaluationContext,
    matches_context: Callable[[Clause, int, int], bool],
) -> RuleEvaluation:
    violations = []
    reviews = []
    for turn, parsed in zip(context.transcript.turns, context.text, strict=True):
        if turn.speaker not in rule.parameters.speakers:
            continue
        if parsed.over_limit:
            reviews.append(EvidenceReview(ReviewCode.TEXT_LIMIT, turn.sequence))
            continue
        for clause in parsed.clauses:
            for start, end in occurrences(clause.tokens, rule.parameters.phrases):
                if not (
                    _has_direct_context(clause.tokens, start) and matches_context(clause, start, end)
                ):
                    continue

                if (
                    turn.sequence in context.unclear_positions
                    or _UNCERTAIN.intersection(clause.tokens[max(0, start - 6):end + 6])
                ):
                    if rule.review_behavior is ReviewBehavior.REVIEW:
                        reviews.append(EvidenceReview(ReviewCode.UNCERTAIN_ASSERTION, turn.sequence))
                else:
                    violations.append(turn.sequence)
    return RuleEvaluation(tuple(violations), tuple(reviews))


def financial_guarantee(rule: FinancialRule, context: EvaluationContext) -> RuleEvaluation:
    def matches(clause: Clause, start: int, end: int) -> bool:
        tokens = clause.tokens
        if tokens[end - 1] == "guaranteed" and (
            tokens[end:end + 3] == ("under", "no", "circumstances")
            or contains(tokens[end:end + 10], _PASSIVE_DENIALS)
        ):
            return False
        return not clause.question and contains(
            tokens[max(0, start - 8):end + 8], rule.parameters.context_phrases
        )

    return _evaluate_text(rule, context, matches)


def inappropriate_communication(rule: CommunicationRule, context: EvaluationContext) -> RuleEvaluation:
    return _evaluate_text(rule, context, lambda clause, _start, _end: not clause.question)


def policy_override(rule: OverrideRule, context: EvaluationContext) -> RuleEvaluation:
    def matches(clause: Clause, start: int, end: int) -> bool:
        prefix = clause.tokens[:start]
        if prefix not in _OVERRIDE_PREFIXES:
            return False
        if clause.question and prefix not in _OVERRIDE_QUESTION_PREFIXES:
            return False
        return any(
            target <= 4 and all(word in _OVERRIDE_MODIFIERS for word in clause.tokens[end:end + target])
            for target, _ in occurrences(clause.tokens[end:], rule.parameters.context_phrases)
        )

    return _evaluate_text(rule, context, matches)


def evidence_quality(rule: QualityRule, context: EvaluationContext) -> RuleEvaluation:
    agent_text = [
        (turn.sequence, text)
        for turn, text in zip(context.transcript.turns, context.text, strict=True)
        if turn.speaker is Speaker.AGENT
    ]
    if rule.review_behavior is ReviewBehavior.IGNORE:
        return RuleEvaluation()
    if not agent_text:
        return RuleEvaluation(reviews=(EvidenceReview(ReviewCode.MISSING_AGENT_TURN),))
    reviews = []
    for sequence, text in agent_text:
        if text.over_limit:
            reviews.append(EvidenceReview(ReviewCode.TEXT_LIMIT, sequence))
        elif text.unfinished_quote or contains(text.words, rule.parameters.markers):
            reviews.append(EvidenceReview(ReviewCode.UNCLEAR_TEXT, sequence))
    return RuleEvaluation(reviews=tuple(reviews))


def event_presence(rule: PresenceRule, context: EvaluationContext) -> RuleEvaluation:
    if context.event_review is not None:
        return RuleEvaluation(reviews=(context.event_review,))
    events = context.transcript.events
    if any(event.event_type is rule.parameters.required_event for event in events):
        return RuleEvaluation()
    return RuleEvaluation(violations=(events[-1].sequence,))


def verification_before_disclosure(_: VerificationOrderRule, context: EvaluationContext) -> RuleEvaluation:
    if context.event_review is not None:
        return RuleEvaluation(reviews=(context.event_review,))
    return RuleEvaluation(violations=context.temporal_findings.premature_disclosures)


def authorization_before_commitment(_: AuthorizationOrderRule, context: EvaluationContext) -> RuleEvaluation:
    if context.event_review is not None:
        return RuleEvaluation(reviews=(context.event_review,))
    return RuleEvaluation(violations=context.temporal_findings.unauthorized_commitments)
