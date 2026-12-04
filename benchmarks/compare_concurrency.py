"""Compare sequential and process auditing on the repository's 100-call sample."""

import argparse
import io
import json
import platform
from math import isclose
from pathlib import Path
from statistics import median
from time import perf_counter

from voice_safety.pipeline.audit import audit_stream
from voice_safety.pipeline.concurrent import DEFAULT_BATCH_SIZE, Concurrency, EngineSettings
from voice_safety.policies.config import load_policy
from voice_safety.policies.rules import EventTrust
from voice_safety.semantic.artifact import read_artifact

_SAMPLE = Path("data/sample/transcripts.jsonl")


def _measure(settings, workers, batch_size, runs):
    engine = settings.build_engine()[0] if workers == 1 else None
    concurrency = Concurrency(settings, workers, batch_size) if workers > 1 else None
    times = []
    for _ in range(runs):
        output = io.StringIO()
        started = perf_counter()
        with _SAMPLE.open("rb") as source:
            summary = audit_stream(
                source, output, io.StringIO(), engine=engine, concurrency=concurrency,
                trust=EventTrust.TRUSTED_FIXTURE,
            )
        times.append(perf_counter() - started)
        if summary.exit_code or summary.as_dict()["audited"] != 100:
            raise RuntimeError("audit did not cleanly process the 100-call sample")
    rows = [json.loads(line) for line in output.getvalue().splitlines()]
    return rows, {"median_ms": median(times) * 1000, "summary": summary.as_dict()}


def _assert_equivalent(left, right):
    for expected, actual in zip(left, right, strict=True):
        for row in (expected, actual):
            row["result"].pop("audited_at")
        for original, parallel in zip(expected["semantic_evidence"], actual["semantic_evidence"], strict=True):
            scores = original.pop("scores")
            others = parallel.pop("scores")
            if not all(isclose(score, others[name], abs_tol=1e-12, rel_tol=0) for name, score in scores.items()):
                raise RuntimeError("semantic scores differ")
        if expected != actual:
            raise RuntimeError("audit results differ")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True, help="Existing trained semantic model")
    parser.add_argument("--workers", type=int, default=2)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--runs", type=int, default=3)
    args = parser.parse_args()
    if args.workers < 2 or args.runs < 1:
        parser.error("use at least two workers and one run")
    policy = load_policy(Path("configs/baseline.yaml"))
    settings = {"deterministic": EngineSettings(policy), "hybrid": EngineSettings(policy, read_artifact(args.model))}
    report = {
        "platform": platform.platform(), "python": platform.python_version(),
        "workers": args.workers, "batch_size": args.batch_size, "runs": args.runs,
    }
    for name, options in settings.items():
        expected, sequential = _measure(options, 1, args.batch_size, args.runs)
        actual, concurrent = _measure(options, args.workers, args.batch_size, args.runs)
        _assert_equivalent(expected, actual)
        report[name] = {"sequential": sequential, "concurrent": concurrent, "equivalent": True}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
