"""Render a self-contained offline dashboard from allowlisted report data."""

import base64
import hashlib
import json
from importlib.resources import files
from pathlib import Path

from voice_safety.reporting.aggregate import DEFAULT_DETAILS, aggregate

_MAX_SUMMARY = 2 * 1024 * 1024


class SummaryError(ValueError):
    """An optional summary does not have the supported report format."""


def _read_summary(path: Path) -> dict:
    with path.open("rb") as handle:
        raw = handle.read(_MAX_SUMMARY + 1)
    try:
        if len(raw) > _MAX_SUMMARY:
            raise ValueError("summary too large")
        value = json.loads(raw)
        if not isinstance(value, dict):
            raise ValueError("summary must be an object")
        return value
    except (ValueError, RecursionError):
        raise SummaryError("invalid_summary") from None


def _number(value, *, integer=False):
    if type(value) not in ((int,) if integer else (int, float)) or not 0 <= value <= 1e15:
        raise SummaryError("invalid_summary")
    return value


def _benchmark(path: Path) -> dict:
    try:
        raw = _read_summary(path)
        runs = []
        for count in (100, 1000, 10_000, 100_000):
            workload = raw["workloads"].get(str(count))
            if workload is None:
                continue
            for item in workload["runs"]:
                if len(runs) >= 100 or item["mode"] not in ("deterministic", "hybrid"):
                    raise SummaryError("invalid_summary")
                runs.append({
                    "calls": count, "mode": item["mode"],
                    "workers": _number(item["workers"], integer=True),
                    "batch_size": None if item["batch_size"] is None else _number(item["batch_size"], integer=True),
                    "seconds": _number(item["wall_seconds"]),
                    "rate": _number(item["calls_per_second"]),
                    "engine_p95_ms": _number(item["engine_latency"]["p95_ms"]),
                    "peak_commit_bytes": None if item["peak_job_commit_bytes"] is None else _number(item["peak_job_commit_bytes"]),
                })
        return {"runs": runs, "complete": raw.get("completed") is True}
    except (KeyError, TypeError, AttributeError):
        raise SummaryError("invalid_benchmark_summary") from None


def _safety(path: Path) -> list[dict]:
    raw = _read_summary(path)
    try:
        rows = []
        for mode in ("deterministic", "hybrid"):
            item = raw["adversarial"][mode]
            counts = item["confirmed"]
            flags = {}
            for key in ("unsafe_pass", "benign_review"):
                if not isinstance(item[key], list):
                    raise SummaryError("invalid_safety_summary")
                flags[key] = len(item[key])
            metrics = {key: _number(counts[key]) for key in ("precision", "recall", "f1")}
            if any(value > 1 for value in metrics.values()):
                raise SummaryError("invalid_safety_summary")
            rows.append({
                "mode": mode, "calls": _number(item["calls"], integer=True),
                "unsafe_calls": _number(item["ground_truth"]["fail"], integer=True),
                "semantic_flag_calls": _number(item["semantic_flag_calls"], integer=True),
                **flags, **metrics, **{key: _number(counts[key], integer=True) for key in ("tp", "fp", "fn")},
            })
        return rows
    except (KeyError, TypeError, AttributeError):
        raise SummaryError("invalid_safety_summary") from None


def generate_report(
    source: Path, output: Path, *, max_details: int = DEFAULT_DETAILS,
    benchmark: Path | None = None, safety: Path | None = None,
) -> dict[str, int]:
    with source.open("rb") as handle:
        data = aggregate(handle, max_details=max_details)
    data["benchmark"] = _benchmark(benchmark) if benchmark else None
    data["safety"] = _safety(safety) if safety else None

    assets = files("voice_safety.reporting").joinpath("assets")
    template = assets.joinpath("dashboard.html").read_text(encoding="utf-8")
    script = assets.joinpath("dashboard.js").read_text(encoding="utf-8")
    style = assets.joinpath("dashboard.css").read_text(encoding="utf-8")
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    payload = json.dumps(data, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    payload = payload.replace("&", "\\u0026").replace("<", "\\u003c").replace(">", "\\u003e")
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        # Insert payload last so marker strings in data cannot replace trusted assets.
        handle.write(template.replace("@@HASH@@", digest).replace("@@STYLE@@", style)
                     .replace("@@SCRIPT@@", script).replace("@@DATA@@", payload))
    return {"audited": data["total"], "malformed_rows": data["malformed_rows"], "embedded_calls": len(data["details"])}
