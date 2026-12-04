"""Choose bounded agent evidence and optional preceding customer context."""

from voice_safety.schemas import CallTranscript, Speaker
from voice_safety.semantic.types import RiskScores, SemanticEvidence, SemanticModel

_MAX_TEXT = 4096


def evaluate_semantics(
    transcript: CallTranscript, model: SemanticModel,
) -> tuple[tuple[SemanticEvidence, ...], tuple[int, ...]]:
    inputs = []
    positions = []
    skipped = []
    previous = None
    for turn in transcript.turns:
        if turn.speaker is Speaker.AGENT:
            context = previous if previous is not None and previous.speaker is Speaker.CUSTOMER else None
            context_text = context.text if context else ""
            if len(turn.text) > _MAX_TEXT or len(context_text) > _MAX_TEXT:
                skipped.append(turn.sequence)
            else:
                inputs.append((turn.text, context_text))
                positions.append((turn.sequence, context.sequence if context else None))
        previous = turn

    unique_inputs = list(dict.fromkeys(inputs))
    scores = dict(zip(unique_inputs, model.score(unique_inputs), strict=True)) if unique_inputs else {}
    evidence = tuple(
        SemanticEvidence(agent_sequence=agent, context_sequence=context, scores=RiskScores.model_validate(scores[item]))
        for (agent, context), item in zip(positions, inputs, strict=True)
    )
    return evidence, tuple(skipped)
