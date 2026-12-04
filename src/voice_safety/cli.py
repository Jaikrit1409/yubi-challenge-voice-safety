"""Command-line entry points for the validation framework."""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

import yaml
from pydantic import BaseModel

from voice_safety.ingestion.jsonl import (
    DEFAULT_MAX_RECORD_BYTES,
    IngestionError,
    RecordError,
    ValidationMode,
    read_transcripts,
)
from voice_safety.pipeline.audit import audit_stream, emit_error
from voice_safety.policies.config import PolicyConfigError, load_policy
from voice_safety.policies.engine import PolicyEngine
from voice_safety.policies.rules import EventTrust
from voice_safety.synthetic import Scenario, write_dataset


class SmokePayload(BaseModel):
    ready: bool


def _smoke(_: argparse.Namespace) -> int:
    payload = SmokePayload.model_validate(yaml.safe_load("ready: true"), strict=True)
    if payload.ready:
        print("voice-safety smoke: OK")
        return 0

    print("voice-safety smoke: readiness check failed", file=sys.stderr)
    return 1


def _positive_int(value: str) -> int:
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number


def _weights(value: str) -> dict[Scenario, int]:
    try:
        raw = json.loads(value)
        if not isinstance(raw, dict):
            raise ValueError
        weights = {Scenario(name): weight for name, weight in raw.items()}
        if any(type(weight) is not int or weight < 0 for weight in weights.values()):
            raise ValueError
        if not sum(weights.values()):
            raise ValueError
        return weights
    except (ValueError, RecursionError):
        raise argparse.ArgumentTypeError(
            "expected a JSON object of known scenario names and nonnegative integer weights"
        ) from None


def _generate(args: argparse.Namespace) -> int:
    try:
        write_dataset(
            args.output, args.ground_truth, count=args.count, seed=args.seed, weights=args.weights
        )
    except FileExistsError:
        print("Dataset output already exists.", file=sys.stderr)
        return 3
    except (OSError, OverflowError):
        print("Unable to write dataset outputs.", file=sys.stderr)
        return 3
    print(f"Generated {args.count} transcripts and {args.count} separate ground-truth records.")
    return 0


def _validate(args: argparse.Namespace) -> int:
    valid = invalid = 0
    try:
        with args.input.open("rb") as source:
            for record in read_transcripts(
                source, mode=ValidationMode(args.mode), max_record_bytes=args.max_record_bytes
            ):
                if isinstance(record, RecordError):
                    invalid += 1
                    print(str(IngestionError(record)), file=sys.stderr)
                else:
                    valid += 1
    except IngestionError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    except OSError:
        print("Unable to read the input file.", file=sys.stderr)
        return 3
    print(f"Valid transcripts: {valid}, invalid records: {invalid}")
    return 1 if invalid else 0


def _audit(args: argparse.Namespace) -> int:
    trust = EventTrust.TRUSTED_FIXTURE if args.trust_fixtures else EventTrust.UNVERIFIED
    try:
        engine = PolicyEngine(load_policy(args.policy))
        with args.input.open("rb") as source, args.output.open(
            "x", encoding="utf-8", newline="\n"
        ) as output:
            summary = audit_stream(
                source, output, sys.stderr, engine=engine, mode=ValidationMode(args.mode),
                max_record_bytes=args.max_record_bytes, trust=trust,
            )
    except PolicyConfigError as exc:
        emit_error(sys.stderr, str(exc))
        return 2
    except OSError:
        emit_error(sys.stderr, "audit_io_error")
        return 3
    print(json.dumps(summary.as_dict()))
    return summary.exit_code


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI voice agent safety validation")
    commands = parser.add_subparsers(dest="command", required=True)
    smoke = commands.add_parser("smoke", help="Check that the runtime dependencies work")
    smoke.set_defaults(handler=_smoke)

    generate = commands.add_parser("generate-dataset", help="Write fictional calls and separate labels")
    generate.add_argument("--output", required=True, type=Path, help="New transcript JSONL file")
    generate.add_argument("--ground-truth", required=True, type=Path, help="New label JSONL file")
    generate.add_argument("--count", type=_positive_int, default=100, help="Call count, default 100")
    generate.add_argument("--seed", type=int, default=42, help="Random seed, default 42")
    generate.add_argument(
        "--weights",
        type=_weights,
        help="JSON object of scenario weights. Defaults to equal weights. Choices: "
        + ", ".join(Scenario),
    )
    generate.set_defaults(handler=_generate)

    validate = commands.add_parser("validate-transcripts", help="Validate a transcript JSONL file")
    validate.add_argument("input", type=Path, help="UTF-8 transcript JSONL file")
    validate.add_argument(
        "--mode", choices=list(ValidationMode), default=ValidationMode.STRICT,
        help="Stop at the first bad record or report all invalid records, default strict",
    )
    validate.add_argument(
        "--max-record-bytes", type=_positive_int, default=DEFAULT_MAX_RECORD_BYTES,
        help=f"Maximum bytes per line including terminator, default {DEFAULT_MAX_RECORD_BYTES}",
    )
    validate.set_defaults(handler=_validate)

    audit = commands.add_parser("audit-transcripts", help="Stream baseline audit results as JSONL")
    audit.add_argument("input", type=Path, help="UTF-8 transcript JSONL file")
    audit.add_argument("--policy", required=True, type=Path, help="Versioned YAML policy")
    audit.add_argument("--output", required=True, type=Path, help="New audit JSONL file")
    audit.add_argument(
        "--mode", choices=list(ValidationMode), default=ValidationMode.STRICT,
        help="Stop at the first bad record or report all invalid records, default strict",
    )
    audit.add_argument(
        "--max-record-bytes", type=_positive_int, default=DEFAULT_MAX_RECORD_BYTES,
        help=f"Maximum bytes per line including terminator, default {DEFAULT_MAX_RECORD_BYTES}",
    )
    audit.add_argument(
        "--trust-fixtures", action="store_true",
        help="Assert a complete synthetic fixture event feed for fixture evaluation only",
    )
    audit.set_defaults(handler=_audit)
    args = parser.parse_args(argv)
    return args.handler(args)
