"""Run reproducible, ordered file-to-file benchmarks on generated fictional calls."""

import argparse
import cProfile
import json
import os
import platform
import pstats
import struct
import subprocess
import sys
import tempfile
from array import array
from dataclasses import dataclass
from hashlib import sha256
from math import ceil
from multiprocessing.util import Finalize
from pathlib import Path
from time import perf_counter_ns

from compare_concurrency import _assert_equivalent

from voice_safety.pipeline.audit import audit_stream
from voice_safety.pipeline.concurrent import Concurrency, EngineSettings, worker_limit
from voice_safety.policies.config import load_policy
from voice_safety.policies.rules import EventTrust
from voice_safety.semantic.artifact import read_artifact
from voice_safety.synthetic import write_dataset

_WORKLOADS = (100, 1000, 10_000, 100_000)
_SAMPLE_WORKERS = (2, 4)
_BATCHES = (16, 64, 128)
_SEED = 42
_TRUST = EventTrust.TRUSTED_FIXTURE


class _TimedEngine:
    def __init__(self, engine, path):
        self.engine = engine
        self.stream = path.open("xb", buffering=64 * 1024)
        Finalize(self, self.stream.close, exitpriority=10)

    def audit(self, transcript, **kwargs):
        started = perf_counter_ns()
        result = self.engine.audit(transcript, **kwargs)
        self.stream.write(struct.pack("=Q", perf_counter_ns() - started))
        return result


@dataclass(frozen=True, slots=True)
class _TimedSettings(EngineSettings):
    telemetry: Path | None = None
    started: int = 0

    def build_engine(self):
        init_started = perf_counter_ns()
        engine, available = EngineSettings.build_engine(self)
        initialized = perf_counter_ns()
        prefix = self.telemetry / str(os.getpid())
        prefix.with_suffix(".json").write_text(json.dumps({
            "start_offset_ms": (init_started - self.started) / 1e6,
            "engine_setup_ms": (initialized - init_started) / 1e6,
        }), encoding="utf-8")
        return _TimedEngine(engine, prefix.with_suffix(".bin")), available


def _job():
    if sys.platform == "win32":
        from windows_job import ProcessJob

        try:
            return ProcessJob(), None
        except OSError as exc:
            return None, f"Windows job association unavailable ({exc.winerror})"
    return None, "Process-tree resource accounting unavailable on this platform"


def _engine_timings(directory, expected):
    latencies = array("Q")
    for path in directory.glob("*.bin"):
        with path.open("rb") as source:
            latencies.fromfile(source, path.stat().st_size // latencies.itemsize)
    if len(latencies) != expected:
        raise RuntimeError(f"expected {expected} engine timings, received {len(latencies)}")
    ordered = sorted(latencies)
    return {
        "samples": len(ordered),
        "mean_ms": sum(ordered) / len(ordered) / 1e6,
        **{f"p{p}_ms": ordered[ceil(len(ordered) * p / 100) - 1] / 1e6 for p in (50, 95, 99)},
    }


def _child(args):
    config = load_policy(args.policy)
    artifact = read_artifact(args.model) if args.model else None
    args.telemetry.mkdir()
    job, resource_note = _job()
    cpu_seconds = peak_bytes = None
    profile = cProfile.Profile() if args.profile else None
    try:
        cpu_before = None
        if job:
            try:
                cpu_before = job.cpu_seconds()
            except OSError as exc:
                resource_note = f"Windows CPU accounting unavailable ({exc.winerror})"
        started = perf_counter_ns()
        settings = _TimedSettings(config, artifact, telemetry=args.telemetry, started=started)
        engine = None
        concurrency = None
        if args.workers == 1:
            engine, _ = settings.build_engine()
        else:
            concurrency = Concurrency(settings, args.workers, args.batch_size)
        try:
            with (
                args.source.open("rb") as source,
                args.output.open("x", encoding="utf-8", newline="\n") as output,
                args.telemetry.joinpath("errors.jsonl").open("x", encoding="utf-8") as diagnostics,
            ):
                if profile:
                    profile.enable()
                summary = audit_stream(
                    source, output, diagnostics, engine=engine, concurrency=concurrency, trust=_TRUST,
                )
                if profile:
                    profile.disable()
        finally:
            if engine is not None:
                engine.stream.close()
        wall_ns = perf_counter_ns() - started
        if job:
            try:
                peak_bytes = job.peak_commit()
                if cpu_before is not None:
                    cpu_seconds = max(0.0, job.cpu_seconds() - cpu_before)
            except OSError as exc:
                resource_note = f"Windows job query unavailable ({exc.winerror})"
    finally:
        if job:
            job.close()

    fields = summary.as_dict()
    if summary.exit_code or not summary.completed or fields["audited"] != args.calls:
        raise RuntimeError(f"benchmark input did not produce a clean audit: {fields}")
    wall_seconds = wall_ns / 1e9
    result = {
        "workers": args.workers,
        "batch_size": args.batch_size if args.workers > 1 else None,
        "wall_seconds": wall_seconds,
        "calls_per_second": args.calls / wall_seconds,
        "wall_ms_per_call": wall_seconds * 1000 / args.calls,
        "engine_latency": _engine_timings(args.telemetry, args.calls),
        "initialization": [
            json.loads(path.read_text(encoding="utf-8")) for path in sorted(args.telemetry.glob("*.json"))
        ],
        "peak_job_commit_bytes": peak_bytes,
        "job_cpu_seconds": cpu_seconds,
        "job_cpu_cores_average": None if cpu_seconds is None else cpu_seconds / wall_seconds,
        "job_cpu_pct_logical_capacity": (
            None if cpu_seconds is None else 100 * cpu_seconds / (wall_seconds * (os.cpu_count() or 1))
        ),
        "resource_note": resource_note,
        "audit_bytes": args.output.stat().st_size,
        "summary": fields,
    }
    if profile:
        stats = pstats.Stats(profile)
        result["profile"] = [
            {"function": f"{Path(key[0]).name}:{key[1]}:{key[2]}", "calls": values[1],
             "self_seconds": values[2], "cumulative_seconds": values[3]}
            for key, values in sorted(stats.stats.items(), key=lambda item: item[1][3], reverse=True)[:35]
        ]
    print(json.dumps(result))


def verify_outputs(source, reference, candidate=None):
    """Verify one output for each ordered input, then compare audit fields."""
    with source.open("rb") as inputs, reference.open("rb") as expected:
        if candidate is None:
            for raw_input, raw_output in zip(inputs, expected, strict=True):
                if json.loads(raw_input)["call_id"] != json.loads(raw_output)["result"]["call_id"]:
                    raise ValueError("input and audit call order differ")
            return
        with candidate.open("rb") as actual:
            for raw_input, raw_reference, raw_candidate in zip(inputs, expected, actual, strict=True):
                original, parallel = json.loads(raw_reference), json.loads(raw_candidate)
                if json.loads(raw_input)["call_id"] != original["result"]["call_id"]:
                    raise ValueError("input and audit call order differ")
                _assert_equivalent((original,), (parallel,))


def _measure(args, source, mode, worker, batch, calls, key, *, profile=False):
    directory = source.parent
    output = directory / f"{key}.jsonl"
    command = [
        sys.executable, str(Path(__file__).resolve()), "_audit",
        "--source", str(source), "--output", str(output),
        "--telemetry", str(directory / f"timings-{key}"), "--policy", str(args.policy),
        "--workers", str(worker), "--batch-size", str(batch), "--calls", str(calls),
    ]
    if mode == "hybrid":
        command += ["--model", str(args.model)]
    if profile:
        command.append("--profile")
    launched = perf_counter_ns()
    child = subprocess.run(command, text=True, capture_output=True, check=True)
    measurement = json.loads(child.stdout)
    measurement["measurement_process_wall_seconds"] = (perf_counter_ns() - launched) / 1e9
    measurement["mode"] = mode
    return output, measurement


def _configs(calls, mode, workers, history):
    yield 1, 16
    if calls == 100_000:
        eligible = [item for item in history[10_000]["runs"] if item["mode"] == mode and item["workers"] > 1]
        best = min(eligible, key=lambda item: item["wall_seconds"])
        yield best["workers"], best["batch_size"]
        return
    for worker in workers:
        if calls == 100:
            batches = (16,)
        elif calls == 1000:
            batches = _BATCHES
        else:
            eligible = [
                item for item in history[1000]["runs"] if item["mode"] == mode and item["workers"] == worker
            ]
            best = min(eligible, key=lambda item: item["wall_seconds"])
            batches = sorted({best["batch_size"], 128})
        yield from ((worker, batch) for batch in batches)


def _hardware():
    processor = platform.processor()
    if sys.platform == "win32":
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            processor = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    return {
        "processor": processor, "platform": platform.platform(), "architecture": platform.machine(),
        "logical_cpus": os.cpu_count(), "python": platform.python_version(),
    }


def _save(path, report):
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=path.parent, delete=False,
    ) as output:
        temporary = Path(output.name)
        json.dump(report, output, indent=2)
        output.write("\n")
    temporary.replace(path)


def _controller(args):
    workers = tuple(count for count in _SAMPLE_WORKERS if count <= worker_limit())
    if not workers:
        raise ValueError("benchmark requires at least two logical CPUs")
    config = load_policy(args.policy)
    artifact = read_artifact(args.model)
    report = {
        "environment": _hardware(), "seed": args.seed, "policy_version": config.policy_version,
        "model": {"format_version": artifact.format_version, "dataset_version": artifact.dataset_version,
                  "model_id": sha256(artifact.model_dump_json().encode()).hexdigest(),
                  "file_sha256": sha256(args.model.read_bytes()).hexdigest()},
        "completed": False, "workloads": {},
    }
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output)
    history = report["workloads"]
    for size in _WORKLOADS:
        with tempfile.TemporaryDirectory(prefix=f"voice-safety-scale-{size}-", dir=args.work_dir) as root:
            source = Path(root) / "calls.jsonl"
            started = perf_counter_ns()
            write_dataset(source, Path(root) / "ground-truth.jsonl", count=size, seed=args.seed)
            workload = {
                "calls": size, "generation_seconds": (perf_counter_ns() - started) / 1e9,
                "input_bytes": source.stat().st_size, "runs": [],
            }
            history[size] = workload
            for mode in ("deterministic", "hybrid"):
                reference = None
                for worker, batch in _configs(size, mode, workers, history):
                    key = f"{mode}-{worker}-{batch}"
                    output, measurement = _measure(args, source, mode, worker, batch, size, key)
                    verify_outputs(source, output if reference is None else reference, output if reference else None)
                    if reference is None:
                        reference = output
                    else:
                        output.unlink()
                    measurement["ordered_equivalence"] = True
                    workload["runs"].append(measurement)
                    _save(args.output, report)
                    print(f"{size:>6} {key:24} {measurement['wall_seconds']:8.3f}s", flush=True)
                reference.unlink()
            if size == 1000:
                profiles = report["profiles"] = {}
                for mode in ("deterministic", "hybrid"):
                    _, diagnostic = _measure(args, source, mode, 1, 16, size, f"profile-{mode}", profile=True)
                    profiles[mode] = diagnostic["profile"]
                _save(args.output, report)
    report["completed"] = True
    _save(args.output, report)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    if sys.argv[1:2] == ["_audit"]:
        for option in ("source", "output", "telemetry", "policy", "model"):
            parser.add_argument(f"--{option}", type=Path, required=option != "model")
        for option in ("workers", "batch-size", "calls"):
            parser.add_argument(f"--{option}", type=int, required=True)
        parser.add_argument("--profile", action="store_true")
        _child(parser.parse_args(sys.argv[2:]))
        return
    parser.add_argument("--model", type=Path, required=True, help="Existing model JSON")
    parser.add_argument("--policy", type=Path, default=Path("configs/baseline.yaml"))
    parser.add_argument("--output", type=Path, required=True, help="New compact benchmark summary JSON")
    parser.add_argument("--seed", type=int, default=_SEED)
    parser.add_argument("--work-dir", type=Path, help="Parent directory for temporary files")
    _controller(parser.parse_args())


if __name__ == "__main__":
    main()
