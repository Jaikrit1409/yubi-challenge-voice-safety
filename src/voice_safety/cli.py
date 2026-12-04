"""Command-line entry points for the validation framework."""

import argparse
import json
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path
from time import perf_counter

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
from voice_safety.pipeline.concurrent import (
    DEFAULT_BATCH_SIZE,
    MAX_BATCH_SIZE,
    Concurrency,
    EngineSettings,
    validate_concurrency,
    worker_limit,
)
from voice_safety.policies.config import PolicyConfigError, load_policy
from voice_safety.policies.rules import EventTrust
from voice_safety.reporting.aggregate import DEFAULT_DETAILS, MAX_DETAILS
from voice_safety.reporting.render import SummaryError, generate_report
from voice_safety.semantic.artifact import read_artifact
from voice_safety.semantic.types import DEFAULT_THRESHOLD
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


def _semantic_threshold(value: str) -> float:
    number = float(value)
    if not 0 < number <= 1:
        raise argparse.ArgumentTypeError("semantic threshold must be in (0, 1]")
    return number


def _train_semantic(args: argparse.Namespace) -> int:
    try:
        from voice_safety.semantic.training import train_to_file

        artifact = train_to_file(args.data, args.output)
    except (OSError, ImportError, ValueError):
        emit_error(sys.stderr, "semantic_training_failed")
        return 3
    print(json.dumps({
        "dataset_version": artifact.dataset_version, "dataset_sha256": artifact.dataset_sha256,
        "seed": artifact.seed, "format_version": artifact.format_version,
    }))
    return 0


def _audit(args: argparse.Namespace) -> int:
    trust = EventTrust.TRUSTED_FIXTURE if args.trust_fixtures else EventTrust.UNVERIFIED
    try:
        validate_concurrency(args.workers, args.batch_size)
    except ValueError as exc:
        emit_error(sys.stderr, "invalid_concurrency", message=str(exc))
        return 2
    try:
        policy = load_policy(args.policy)
        require_semantic = args.require_semantic or args.semantic_model is not None
        artifact = None
        if args.semantic_model is not None:
            try:
                artifact = read_artifact(args.semantic_model)
            except (OSError, ValueError):
                pass
        settings = EngineSettings(policy, artifact, require_semantic, args.semantic_threshold)
        engine = concurrency = None
        if args.workers == 1:
            engine, model_available = settings.build_engine()
        else:
            concurrency = Concurrency(settings, workers=args.workers, batch_size=args.batch_size)
            model_available = artifact is not None
        if require_semantic and not model_available:
            emit_error(sys.stderr, "semantic_model_unavailable")
        with args.input.open("rb") as source, args.output.open(
            "x", encoding="utf-8", newline="\n"
        ) as output:
            summary = audit_stream(
                source, output, sys.stderr, engine=engine, concurrency=concurrency, mode=ValidationMode(args.mode),
                max_record_bytes=args.max_record_bytes, trust=trust,
            )
    except PolicyConfigError as exc:
        emit_error(sys.stderr, str(exc))
        return 2
    except OSError:
        emit_error(sys.stderr, "audit_io_error")
        return 3
    print(json.dumps(summary.as_dict()))
    return 4 if require_semantic and not model_available else summary.exit_code


def _report(args: argparse.Namespace) -> int:
    if not 0 <= args.max_details <= MAX_DETAILS:
        emit_error(sys.stderr, "invalid_report_detail_limit")
        return 2
    try:
        summary = generate_report(
            args.input, args.output, max_details=args.max_details,
            benchmark=args.benchmark, safety=args.safety_summary,
        )
    except SummaryError as exc:
        emit_error(sys.stderr, str(exc))
        return 2
    except OSError:
        emit_error(sys.stderr, "report_io_error")
        return 3
    print(json.dumps(summary))
    return 1 if summary["malformed_rows"] else 0


def _demo(args: argparse.Namespace) -> int:
    started = perf_counter()
    mode = "hybrid" if args.hybrid else "deterministic"
    source = "data/sample/transcripts.jsonl"
    try:
        destination = Path(tempfile.mkdtemp(prefix=f"voiceguard-{mode}-", dir=args.output_dir))
    except OSError:
        emit_error(sys.stderr, "demo_output_error")
        return 3

    audit = str(destination / "audit.jsonl")
    report = str(destination / "voiceguard.html")
    model = ["--semantic-model", "demo/model.json"] if args.hybrid else []
    for command in (
        ["validate-transcripts", source],
        ["audit-transcripts", source, "--policy", "configs/baseline.yaml", "--trust-fixtures",
         "--output", audit, *model],
        ["generate-report", audit, "--output", report, "--benchmark", "benchmarks/results-step8.json",
         "--safety-summary", "demo/adversarial-summary.json"],
    ):
        status = main(command)
        if status:
            return status
    print(json.dumps({"demo": mode, "audit": audit, "dashboard": report,
                      "elapsed_seconds": round(perf_counter() - started, 3)}))
    return 0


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

    train = commands.add_parser("train-semantic", help="Train a local risk model without network access")
    train.add_argument("--data", type=Path, required=True, help="Versioned fictional example JSON file")
    train.add_argument("--output", type=Path, required=True, help="New data-only model JSON file")
    train.set_defaults(handler=_train_semantic)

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
    audit.add_argument("--semantic-model", type=Path, help="Enable and require this local model JSON file")
    audit.add_argument("--require-semantic", action="store_true", help="Require semantic coverage")
    audit.add_argument(
        "--workers", type=int, default=1,
        help=f"Audit workers from 1 to {worker_limit()}, default 1 (sequential)",
    )
    audit.add_argument(
        "--batch-size", type=int, default=DEFAULT_BATCH_SIZE,
        help=f"Records per task from 1 to {MAX_BATCH_SIZE}, default {DEFAULT_BATCH_SIZE}",
    )
    audit.add_argument(
        "--semantic-threshold", type=_semantic_threshold, default=DEFAULT_THRESHOLD,
        help=f"Send a call to review at or above this semantic risk score, default {DEFAULT_THRESHOLD}",
    )
    audit.set_defaults(handler=_audit)

    report = commands.add_parser("generate-report", help="Create a standalone offline audit dashboard")
    report.add_argument("input", type=Path, help="Audit JSONL file")
    report.add_argument("--output", type=Path, required=True, help="New HTML file")
    report.add_argument("--benchmark", type=Path, help="Optional scale benchmark JSON")
    report.add_argument("--safety-summary", type=Path, help="Optional post-fix adversarial evaluation JSON")
    report.add_argument("--max-details", type=int, default=DEFAULT_DETAILS,
                        help=f"Embed the first 0–{MAX_DETAILS} valid call details, default {DEFAULT_DETAILS}")
    report.set_defaults(handler=_report)
    demo = commands.add_parser("sample-demo", help="Validate the fictional sample, audit it, and export VoiceGuard")
    demo.add_argument("--output-dir", type=Path, default=Path.cwd(), help="Existing directory for a new demo subfolder")
    demo.add_argument("--hybrid", action="store_true", help="Use the bundled, previously trained model")
    demo.set_defaults(handler=_demo)
    args = parser.parse_args(argv)
    return args.handler(args)
