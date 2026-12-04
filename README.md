# Yubi Engineering Campus Challenge

Problem 4 — foundation for auditing AI voice agents against safety policies and invariants.

## Run locally on Windows

From the repository root, use the existing Python 3.12 virtual environment directly.

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
.\scripts\smoke.cmd
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m pip check
```

The smoke command validates a fixed in-memory YAML value with Pydantic and prints `voice-safety smoke: OK`. You can also run it with `.\.venv\Scripts\python.exe -m voice_safety smoke`.

## Generate and validate fictional calls

The repository sample contains 100 transcripts in `data/sample/transcripts.jsonl` and a separate evaluation file, `data/sample/ground_truth.jsonl`. Validate only the transcript file.

```powershell
.\.venv\Scripts\python.exe -m voice_safety validate-transcripts data/sample/transcripts.jsonl
New-Item -ItemType Directory -Force data/generated
.\.venv\Scripts\python.exe -m voice_safety generate-dataset --count 10000 --seed 42 --output data/generated/transcripts.jsonl --ground-truth data/generated/ground_truth.jsonl
.\.venv\Scripts\python.exe -m voice_safety validate-transcripts data/generated/transcripts.jsonl --mode tolerant --max-record-bytes 1048576
```

Keep bulk outputs under the ignored `data/generated/` directory. Output files must be new, and parent directories must exist. The generator defaults to 100 calls, seed 42, and equal weights across ten scenarios. For a custom mix, pass a JSON object such as `--weights '{"compliant":3,"ambiguous_review":1}'`. Omitted scenarios get weight zero. Run `generate-dataset --help` for all scenario names.

The validator checks file format, schema, timeline ordering, and duplicate call IDs. Strict mode stops on the first error. Tolerant mode reports each invalid line and a final count. Errors contain a one-based line number and a fixed code. Exit codes are `0` for success, `1` for invalid records, `2` for invalid command arguments, and `3` for I/O or output creation failures. Structural validation accepts validly formed examples from all ten scenarios.

The transcript format, trust boundary, and expected rule identifiers are project-defined assumptions. Ground truth is for evaluation and stays outside the audit input. See the [architecture notes](docs/architecture.md) for the data contract, resource limits, and measured results.

## Run in Docker

```powershell
docker build -t voice-safety:step1 .
docker run --rm --network none voice-safety:step1 smoke
```

Dependency installation and image builds may need network access. Smoke execution is offline.

See the [proposed architecture](docs/architecture.md), [submission outline](SUBMISSION.md), and [AI assistance log](docs/ai_assistance_log.md).
