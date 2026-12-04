"""Safe data-only model loading and local inference."""

from hashlib import sha256
from pathlib import Path

import numpy as np
from scipy.sparse import hstack
from scipy.special import expit
from sklearn.feature_extraction.text import TfidfVectorizer

from voice_safety.semantic.artifact import ModelArtifact, read_artifact
from voice_safety.semantic.types import Risk, RiskScores

SEED = 42
_FEATURES = (
    (0, "word", (1, 2), 2000, 1.0),
    (0, "char_wb", (3, 5), 4000, 1.0),
    (1, "word", (1, 2), 1000, 0.35),
)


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
    return LocalSemanticModel(read_artifact(path))
