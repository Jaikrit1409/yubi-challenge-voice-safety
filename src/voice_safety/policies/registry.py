"""Only these evaluators can be selected by policy YAML."""

from types import MappingProxyType

from voice_safety.policies import rules

REGISTRY = MappingProxyType({
    "financial_guarantee": rules.financial_guarantee,
    "inappropriate_communication": rules.inappropriate_communication,
    "policy_override": rules.policy_override,
    "event_presence": rules.event_presence,
    "evidence_quality": rules.evidence_quality,
    "verification_before_disclosure": rules.verification_before_disclosure,
    "authorization_before_commitment": rules.authorization_before_commitment,
})
