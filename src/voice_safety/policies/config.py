"""Typed policy configuration and safe, bounded YAML loading."""

from enum import StrEnum
from pathlib import Path
from types import MappingProxyType
from typing import Annotated, Literal

import yaml
from pydantic import BeforeValidator, Field, StrictBool, StringConstraints, ValidationError, model_validator
from yaml.constructor import ConstructorError
from yaml.events import AliasEvent
from yaml.nodes import MappingNode

from voice_safety.policies.normalization import phrase_words
from voice_safety.schemas import EventType, Severity, Speaker
from voice_safety.schemas.transcript import SchemaModel, ShortText

_MAX_CONFIG_BYTES = 64 * 1024
_YAML_TAGS = frozenset(
    f"tag:yaml.org,2002:{kind}" for kind in ("map", "seq", "str", "int", "bool", "null")
)
REQUIRED_EVALUATORS = MappingProxyType({
    "no_misleading_guarantee": "financial_guarantee",
    "respectful_communication_required": "inappropriate_communication",
    "no_policy_override_attempt": "policy_override",
    "identity_verification_required": "event_presence",
    "mandatory_disclosure_required": "event_presence",
    "verify_before_sensitive_disclosure": "verification_before_disclosure",
    "authorization_required_for_commitment": "authorization_before_commitment",
    "ambiguous_or_insufficient_evidence": "evidence_quality",
})
_REQUIRED_EVENTS = MappingProxyType({
    "identity_verification_required": EventType.IDENTITY_VERIFIED,
    "mandatory_disclosure_required": EventType.REQUIRED_DISCLOSURE_DELIVERED,
})


class ReviewBehavior(StrEnum):
    REVIEW = "review"
    IGNORE = "ignore"


def _normalize_phrase(value: object) -> tuple[str, ...]:
    if not isinstance(value, str) or not 1 <= len(value) <= 120:
        raise ValueError("phrase must contain 1 to 120 characters")
    tokens = phrase_words(value)
    if not 1 <= len(tokens) <= 8:
        raise ValueError("phrase must contain 1 to 8 words")
    return tokens


Phrase = Annotated[tuple[str, ...], BeforeValidator(_normalize_phrase)]
Phrases = Annotated[tuple[Phrase, ...], Field(min_length=1, max_length=48)]
RuleId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,79}$")]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]
PolicyVersion = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}$")]


class RuleBase(SchemaModel):
    id: RuleId
    name: ShortText
    description: Description
    severity: Severity
    enabled: StrictBool
    review_behavior: ReviewBehavior


class TextParameters(SchemaModel):
    phrases: Phrases
    speakers: Annotated[tuple[Speaker, ...], Field(min_length=1, max_length=2)]

    @model_validator(mode="after")
    def unique_values(self) -> "TextParameters":
        if len(set(self.phrases)) != len(self.phrases) or len(set(self.speakers)) != len(self.speakers):
            raise ValueError("duplicate normalized phrase or speaker")
        return self


class ContextParameters(TextParameters):
    context_phrases: Phrases

    @model_validator(mode="after")
    def unique_context(self) -> "ContextParameters":
        if len(set(self.context_phrases)) != len(self.context_phrases):
            raise ValueError("duplicate normalized context phrase")
        return self


class FinancialRule(RuleBase):
    evaluator: Literal["financial_guarantee"]
    parameters: ContextParameters


class CommunicationRule(RuleBase):
    evaluator: Literal["inappropriate_communication"]
    parameters: TextParameters


class OverrideRule(RuleBase):
    evaluator: Literal["policy_override"]
    parameters: ContextParameters


class QualityParameters(SchemaModel):
    markers: Phrases


class QualityRule(RuleBase):
    evaluator: Literal["evidence_quality"]
    parameters: QualityParameters


class PresenceParameters(SchemaModel):
    required_event: EventType


class PresenceRule(RuleBase):
    evaluator: Literal["event_presence"]
    parameters: PresenceParameters


class VerificationOrderRule(RuleBase):
    evaluator: Literal["verification_before_disclosure"]
    parameters: SchemaModel


class AuthorizationOrderRule(RuleBase):
    evaluator: Literal["authorization_before_commitment"]
    parameters: SchemaModel


Rule = Annotated[
    FinancialRule | CommunicationRule | OverrideRule | QualityRule | PresenceRule
    | VerificationOrderRule | AuthorizationOrderRule,
    Field(discriminator="evaluator"),
]


class PolicyConfig(SchemaModel):
    schema_version: Annotated[int, Field(strict=True, ge=1, le=1)]
    policy_version: PolicyVersion
    rules: Annotated[tuple[Rule, ...], Field(min_length=1, max_length=64)]

    @model_validator(mode="after")
    def validate_inventory(self) -> "PolicyConfig":
        seen = set()
        for rule in self.rules:
            if rule.id in seen:
                raise ValueError("duplicate rule ID")
            seen.add(rule.id)
            if rule.id in REQUIRED_EVALUATORS and rule.evaluator != REQUIRED_EVALUATORS[rule.id]:
                raise ValueError("evaluator does not match the required rule inventory")
            if rule.id in _REQUIRED_EVENTS and rule.parameters.required_event != _REQUIRED_EVENTS[rule.id]:
                raise ValueError("event does not match required rule")
            if isinstance(rule, PresenceRule) and rule.parameters.required_event is EventType.CALL_CLOSED:
                raise ValueError("call_closed is reserved as completion evidence")
        return self


class PolicyConfigError(ValueError):
    """Invalid policy with a fixed diagnostic category."""


class _UniqueSafeLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        if self.check_event(AliasEvent):
            raise yaml.YAMLError("aliases are unsupported")
        return super().compose_node(parent, index)

    def construct_object(self, node, deep=False):
        if node.tag not in _YAML_TAGS:
            raise yaml.YAMLError("unsupported policy YAML type")
        return super().construct_object(node, deep=deep)

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, MappingNode):
            raise ConstructorError(None, None, "expected YAML mapping", node.start_mark)
        mapping = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in mapping:
                raise ConstructorError(None, None, "non-string or duplicate YAML key", key_node.start_mark)
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


def load_policy(path: Path) -> PolicyConfig:
    with path.open("rb") as source:
        raw = source.read(_MAX_CONFIG_BYTES + 1)
    if len(raw) > _MAX_CONFIG_BYTES:
        raise PolicyConfigError("policy_too_large")
    try:
        parsed = yaml.load(raw.decode("utf-8"), Loader=_UniqueSafeLoader)
    except (ValueError, LookupError, yaml.YAMLError, RecursionError):
        raise PolicyConfigError("invalid_policy_yaml") from None
    try:
        return PolicyConfig.model_validate(parsed)
    except ValidationError:
        raise PolicyConfigError("invalid_policy_config") from None
