"""Safe data-only model loading and local inference."""

from hashlib import sha256
from pathlib import Path
from typing import Annotated, Literal

import numpy as np
from pydantic import Field, FiniteFloat, StringConstraints, model_validator
from scipy.sparse import hstack
from scipy.special import expit
from sklearn.feature_extraction.text import TfidfVectorizer

from voice_safety.schemas.transcript import SchemaModel
from voice_safety.semantic.types import Risk, RiskScores

SEED = 42
_MAX_ARTIFACT_BYTES = 8 * 1024 * 1024
_FEATURES = (
    (0, "word", (1, 2), 2000, 1.0),
    (0, "char_wb", (3, 5), 4000, 1.0),
    (1, "word", (1, 2), 1000, 0.35),
)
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


def vectorizer(index: int, vocabulary: dict[str, int] | None = None) -> TfidfVectorizer:
    _, analyzer, ngrams, limit, _ = _FEATURES[index]
    return TfidfVectorizer(
        analyzer=analyzer, ngram_range=ngrams, max_features=limit,
        strip_accents="unicode", sublinear_tf=True, vocabulary=vocabulary,
    )


def feature_matrix(vectorizers, inputs: list[tuple[str, str]], *, fit: bool = False):
    matrices = []
    for transformer, (column, _, _, _, weight) in zip(vectorizers, _FEATURES, strict=True):
        texts = [item[column] for item in inputs]
        transform = transformer.fit_transform if fit else transformer.transform
        matrices.append(transform(texts) * weight)
    return hstack(matrices, format="csr")


class LocalSemanticModel:
    def __init__(self, artifact: ModelArtifact) -> None:
        self.model_id = sha256(artifact.model_dump_json().encode()).hexdigest()
        self.dataset_sha256 = artifact.dataset_sha256
        self._vectorizers = []
        for index, block in enumerate(artifact.blocks):
            transformer = vectorizer(index, {term: order for order, term in enumerate(block.vocabulary)})
            transformer.idf_ = np.array(block.idf)
            self._vectorizers.append(transformer)
        self._coefficients = np.array(artifact.coefficients)
        self._intercepts = np.array(artifact.intercepts)

    def score(self, inputs: list[tuple[str, str]]) -> list[RiskScores]:
        if not inputs:
            return []
        matrix = feature_matrix(self._vectorizers, inputs)
        risks = expit(matrix @ self._coefficients.T + self._intercepts)
        return [
            RiskScores(
                **dict(zip((risk.value for risk in Risk), values, strict=True)),
                benign=float(np.prod(1 - values)),
            )
            for values in risks
        ]


def load_model(path: Path) -> LocalSemanticModel:
    with path.open("rb") as source:
        raw = source.read(_MAX_ARTIFACT_BYTES + 1)
    if len(raw) > _MAX_ARTIFACT_BYTES:
        raise ValueError("model artifact exceeds size cap")
    return LocalSemanticModel(ModelArtifact.model_validate_json(raw))
