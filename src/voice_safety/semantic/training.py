"""Offline training on explicitly partitioned fictional language families."""

import unicodedata
from enum import StrEnum
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import model_validator
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from voice_safety.schemas.transcript import SchemaModel, ShortText, Text
from voice_safety.semantic.artifact import FeatureBlock, ModelArtifact
from voice_safety.semantic.model import SEED, feature_matrix, vectorizer
from voice_safety.semantic.types import Risk


class Split(StrEnum):
    TRAIN = "train"
    VALIDATION = "validation"
    TEST = "test"


class Example(SchemaModel):
    split: Split
    family: ShortText
    agent: Text
    context: str = ""
    risks: tuple[Risk, ...]

    @model_validator(mode="after")
    def check_risks(self) -> "Example":
        if len(set(self.risks)) != len(self.risks):
            raise ValueError("duplicate example risk")
        return self

    @property
    def inputs(self) -> tuple[str, str]:
        return self.agent, self.context


class Dataset(SchemaModel):
    version: Literal["fictional-risk-v1"]
    examples: tuple[Example, ...]

    @model_validator(mode="after")
    def check_splits(self) -> "Dataset":
        families = {}
        agent_text = set()
        for item in self.examples:
            normalized = " ".join(unicodedata.normalize("NFKC", item.agent).casefold().split())
            if normalized in agent_text:
                raise ValueError("duplicate agent text")
            agent_text.add(normalized)
            if families.setdefault(item.family, item.split) != item.split:
                raise ValueError("paraphrase family crosses splits")
        if {item.split for item in self.examples} != set(Split):
            raise ValueError("all dataset splits must be present")
        return self


def load_dataset(path: Path) -> tuple[Dataset, str]:
    raw = path.read_bytes()
    return Dataset.model_validate_json(raw), sha256(raw).hexdigest()


def train(dataset: Dataset, dataset_sha256: str) -> ModelArtifact:
    examples = [item for item in dataset.examples if item.split is Split.TRAIN]
    vectorizers = [vectorizer(index) for index in range(3)]
    matrix = feature_matrix(vectorizers, [item.inputs for item in examples], fit=True)
    coefficients = []
    intercepts = []
    with threadpool_limits(limits=1):
        for risk in Risk:
            estimator = LogisticRegression(
                solver="liblinear", C=2.0, class_weight="balanced", max_iter=1000, random_state=SEED
            )
            estimator.fit(matrix, [risk in item.risks for item in examples])
            coefficients.append(tuple(estimator.coef_[0]))
            intercepts.append(float(estimator.intercept_[0]))
    blocks = [
        FeatureBlock(
            vocabulary=tuple(transformer.get_feature_names_out()), idf=tuple(transformer.idf_)
        )
        for transformer in vectorizers
    ]
    return ModelArtifact(
        format_version=1, dataset_version=dataset.version, dataset_sha256=dataset_sha256,
        seed=SEED, blocks=tuple(blocks), coefficients=tuple(coefficients), intercepts=tuple(intercepts),
    )


def train_to_file(dataset_path: Path, output: Path) -> ModelArtifact:
    dataset, digest = load_dataset(dataset_path)
    model = train(dataset, digest)
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(model.model_dump_json() + "\n")
    return model
