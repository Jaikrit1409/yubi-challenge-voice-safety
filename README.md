# VoiceGuard

VoiceGuard audits AI voice-agent transcripts for Yubi Engineering Campus Challenge **Problem 4 — AI Voice Agent Safety & Invariant Verification**. The target workload is 100,000 calls per day. The tool gives reviewers structured, reproducible evidence about disclosures, commitments, and risky language so they can focus on confirmed findings and unresolved calls.

## Quick start

With Docker Desktop running, paste this single PowerShell command from the repository root. It builds the image, then validates and audits the complete fictional hybrid sample offline and writes JSONL and HTML to a new subdirectory of `reports/`. The timer covers both the build and the demo.

```powershell
& {
    $clock = [Diagnostics.Stopwatch]::StartNew()
    docker build --no-cache --progress plain -t voiceguard .
    if ($LASTEXITCODE -ne 0) { throw "Docker build failed ($LASTEXITCODE)." }
    docker run --rm --network none --mount "type=bind,source=$((Resolve-Path reports).Path),target=/reports" voiceguard sample-demo --output-dir /reports --hybrid
    if ($LASTEXITCODE -ne 0) { throw "Sample demo failed ($LASTEXITCODE)." }
    $clock.Stop()
    "Build and demo: {0:F2} seconds" -f $clock.Elapsed.TotalSeconds
    if ($clock.Elapsed.TotalSeconds -gt 180) { throw "Build and demo exceeded 180 seconds." }
}
```

Omit `--hybrid` for deterministic mode. Each invocation prints the new output paths. Open `voiceguard.html` from the reported folder in a browser. The build may access package registries and obtain the pinned base image if it is absent. The image contains the sample input, policy, model, summaries, and HTML assets. See [submission timings](SUBMISSION.md#empirical-benchmarks--performance-metrics) for the measured run conditions.

### Local setup and demo

Python 3.12 is required. These commands use the Windows virtual environment directly and need no shell activation.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
.\.venv\Scripts\python.exe -m voice_safety sample-demo --output-dir reports --hybrid
```

If `.venv` already exists, use it. Omit `--hybrid` for deterministic mode. The core uses Pydantic and safe PyYAML, optional ML uses scikit-learn and SciPy, and the dashboard uses vanilla JavaScript and SVG. Exact pins are in `requirements.txt`, `requirements-semantic.txt`, and `requirements-dev.txt`. The image also pins the Python base digest.

## Architecture

```mermaid
flowchart LR
    A[Transcript JSONL] --> B[Streaming validation and duplicate detection]
    B --> C[Bounded ordered audit pipeline]
    C --> D[Deterministic rules and temporal invariants]
    C --> E[Optional semantic review]
    D --> F[Audit JSONL]
    E --> F
    F --> G[Offline VoiceGuard report]
    H[Benchmark and safety summaries] --> G
```

- `src/voice_safety/` contains the schemas, ingest reader, policy and invariant engines, optional ML, process scheduler, and report renderer.
- `configs/` contains the versioned rules. `data/` contains fictional sample, training, and adversarial fixtures with separate labels.
- `demo/` contains the small model artifact and post-fix summary used by the demo. The model was already trained on fictional data and its SHA-256 matches the benchmark.
- `tests/` covers unit, integration, invariant, and adversarial behavior. `benchmarks/` contains the runners and measured results. `reports/` holds ignored local outputs.

## Input, findings, and dashboard

The input uses version-1 call records with a UUID, aware timestamps, and separate turn and event arrays. All entries share a contiguous timeline. See `data/sample/transcripts.jsonl` for complete input. This abbreviated fictional call excerpt shows how evidence positions are represented.

```json
{"schema_version":1,"call_id":"8fcb4a53-dcb0-4e85-9e7b-000000000032","events":[{"sequence":3,"event_type":"sensitive_information_disclosed"},{"sequence":4,"event_type":"identity_verified"}]}
```

Given a trusted complete feed, the ordered events above yield a finding like the following excerpt.

```json
{"rule_id":"verify_before_sensitive_disclosure","severity":"critical","evidence_sequences":[3]}
```

Policy 1.2.0 checks misleading guarantees, inappropriate communication, override attempts, missing identity verification, missing mandatory disclosure, disclosure before verification, and commitment without a preceding unused authorization. Verification persists within a call. Authorization is consumed by the next commitment. Later events cannot erase prior findings. Confirmed findings take precedence over advisory reviews.

To report on an existing audit, supply its JSONL and a new output path.

```powershell
.\.venv\Scripts\python.exe -m voice_safety generate-report reports/audit.jsonl --output reports/voiceguard-new.html --benchmark benchmarks/results-step8.json --safety-summary demo/adversarial-summary.json --max-details 100
```

The dashboard aggregates all valid audit rows and limits the searchable inspector to the first embedded calls. It shows findings, evidence positions, review reasons, and advisory risk scores. The export omits raw transcripts. Both summary inputs are optional. Use `--max-details 0` for aggregates only. Use `audit-transcripts --help` for strict or tolerant ingestion, fixture trust, optional semantic scores, and worker controls.

## Measured results and limits

On Windows 11, Python 3.12.6, and an Intel Core i5-11400H with 12 logical CPUs, four workers with batches of 128 audited 100,000 fictional calls in **38.67 s deterministic** (2,585.9 calls/s) and **90.12 s hybrid** (1,109.6 calls/s). Outputs matched sequential runs. Sequential mode was faster on small files. See the [benchmark summary](benchmarks/results-step8.json).

The original fictional sample reached 100% rule-level F1. The independently authored adversarial set scored 82.0% before fixes and **90.0% after fixes on the same cases**. Hybrid passed **5 of 27** labeled unsafe calls. The held-out semantic classifier reached 53.3% F1 and 44.4% recall. PASS means no violation was detected within the evaluated scope. Fixture trust does not authenticate production events. Semantic scores only prompt review. Fictional workloads do not establish real-world accuracy or capacity.

Production work would require authenticated and scoped event feeds, independent evaluation on consented representative data, stronger review handling for uncertain calls, and sustained load testing with operational monitoring.

## Verification

```powershell
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -m voice_safety smoke
git diff --check
```

See the [submission](SUBMISSION.md), [architecture](docs/architecture.md), [AI audit log](docs/ai_assistance_log.md), and [technical defense guide](docs/technical_defense.md).
