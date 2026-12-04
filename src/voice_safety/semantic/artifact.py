"""Validated, dependency-free semantic model artifact format."""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, FiniteFloat, StringConstraints, model_validator

from voice_safety.schemas.transcript import SchemaModel

_MAX_ARTIFACT_BYTES = 8 * 1024 * 1024
Digest = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class FeatureBlock(SchemaModel):
    vocabulary: Annotated[tuple[str, ...], Field(min_length=1, max_length=4000)]
    idf: tuple[Annotated[FiniteFloat, Field(gt=0)], ...]

    @model_validator(mode="after")
    def check_dimensions(self) -> "FeatureBlock":
        if len(self.vocabulary) != len(self.idf) or len(set(self.vocabulary)) != len(self.idf):
            raise ValueError("invalid feature dimensions")
        return self


class ModelArtifact(SchemaModel):
    format_version: Literal[1]
    dataset_version: Literal["fictional-risk-v1"]
    dataset_sha256: Digest
    seed: Literal[42]
    blocks: tuple[FeatureBlock, FeatureBlock, FeatureBlock]
    coefficients: tuple[tuple[FiniteFloat, ...], tuple[FiniteFloat, ...], tuple[FiniteFloat, ...]]
    intercepts: tuple[FiniteFloat, FiniteFloat, FiniteFloat]

    @model_validator(mode="after")
    def check_dimensions(self) -> "ModelArtifact":
        width = sum(len(block.idf) for block in self.blocks)
        if any(len(row) != width for row in self.coefficients):
            raise ValueError("invalid classifier dimensions")
        return self



def read_artifact(path: Path) -> ModelArtifact:
    with path.open("rb") as source:
        raw = source.read(_MAX_ARTIFACT_BYTES + 1)
    if len(raw) > _MAX_ARTIFACT_BYTES:
        raise ValueError("model artifact exceeds size cap")
    return ModelArtifact.model_validate_json(raw)
