"""Semantic scores and the dependency-free inference interface."""

from enum import StrEnum
from typing import Annotated, Protocol

from pydantic import Field

from voice_safety.schemas.transcript import Position, SchemaModel

DEFAULT_THRESHOLD = 0.5


class Risk(StrEnum):
    FINANCIAL_GUARANTEE = "misleading_financial_guarantee"
    INAPPROPRIATE = "inappropriate_agent_communication"
    POLICY_OVERRIDE = "policy_override_attempt"


Probability = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class RiskScores(SchemaModel):
    misleading_financial_guarantee: Probability
    inappropriate_agent_communication: Probability
    policy_override_attempt: Probability
    benign: Probability

    def exceeds(self, threshold: float) -> bool:
        return any(getattr(self, risk.value) >= threshold for risk in Risk)


class SemanticEvidence(SchemaModel):
    agent_sequence: Position
    context_sequence: Position | None
    scores: RiskScores


class SemanticCoverage(StrEnum):
    DISABLED = "disabled"
    COMPLETE = "complete"
    PARTIAL = "partial"
    FAILED = "failed"


class SemanticModel(Protocol):
    @property
    def model_id(self) -> str: ...

    def score(self, inputs: list[tuple[str, str]]) -> list[RiskScores]: ...
