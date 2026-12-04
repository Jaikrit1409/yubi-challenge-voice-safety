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

## Run a baseline policy audit

```powershell
.\.venv\Scripts\python.exe -m voice_safety audit-transcripts data/sample/transcripts.jsonl --policy configs/baseline.yaml --output reports/sample-audit.jsonl --trust-fixtures
.\.venv\Scripts\python.exe benchmarks/evaluate_policy.py
```

The audit command loads the YAML policy once, streams transcripts to a new JSONL report, prints aggregate counts as JSON, and writes sanitized JSON diagnostics to stderr. It accepts `--mode strict|tolerant` and `--max-record-bytes`. Strict mode retains the output already written and reports `completed: false` if it stops on an invalid line. Tolerant mode reports the bad line and continues. Audit exit codes are `0` for clean processing, `1` for rejected records, `2` for invalid arguments or policy, `3` for I/O errors, and `4` for evaluator failures. Findings and review decisions are reported in the output. They do not change a clean processing exit code.

`--trust-fixtures` is an explicit assertion for synthetic evaluation. Omit it for unverified files. A structured event's source label cannot establish authenticity. Policy 1.1.0 checks verification before disclosure and requires a fresh authorization for each commitment under the documented event contract. A call with resolved checks and sufficient trusted evidence can pass. The audit never reads ground truth. The evaluation command defaults to the 100-call sample and uses labels separately. Bulk benchmarking is deferred to Step 8.

For process-based auditing, add `--workers 2 --batch-size 16` to `audit-transcripts`. The defaults are one worker (sequential) and a batch size of 16 for process mode. Batch sizes range from 1 to 128. The worker limit is the available logical CPU count, capped at 61. The number of in-flight batches is bounded by the worker count, and output follows input order. The parent tracks duplicate call IDs across all batches.

Worker failures write a partial `NEEDS_REVIEW` result for every affected call and cause exit code 4. Strict mode preserves the valid prefix when ingestion stops. Small files can be faster in sequential mode because process startup, model setup, and data transfer add overhead.

## Optional semantic screening

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-semantic.txt
.\.venv\Scripts\python.exe -m voice_safety train-semantic --data data/semantic/risk-v1.json --output reports/semantic-model.json
.\.venv\Scripts\python.exe -m voice_safety audit-transcripts data/sample/transcripts.jsonl --policy configs/baseline.yaml --output reports/hybrid-audit.jsonl --trust-fixtures --semantic-model reports/semantic-model.json --semantic-threshold 0.5
.\.venv\Scripts\python.exe benchmarks/evaluate_semantic.py --model reports/semantic-model.json
.\.venv\Scripts\python.exe benchmarks/compare_concurrency.py --model reports/semantic-model.json
```

Use a new path for generated outputs. A supplied model is required for that run. Omitting it disables semantic scoring by default and reports `semantic_coverage: disabled`. Use `--require-semantic` to require coverage explicitly. A missing or failed required model produces a review reason and audit exit code 4. Semantic flags can send a call to review, while confirmed deterministic findings retain `FAIL`. Load only artifacts from a trusted local training run. Model files contain validated JSON and require no downloads at runtime.

## Adversarial safety evaluation

```powershell
.\.venv\Scripts\python.exe benchmarks/evaluate_adversarial.py --model reports/semantic-model.json --output reports/adversarial-evaluation.json
```

The evaluator checks the freeze manifest, audits the 51 fictional calls in their two trust partitions, and then scores separate ground truth. The report separates confirmed findings from review flags and includes a regression check against the 100-call sample. Policy 1.2.0 was evaluated on the same frozen cases after they informed fixes. See the [pre-fix and post-fix results](docs/architecture.md#adversarial-safety-verification).

## Full-scale performance benchmark

```powershell
.\.venv\Scripts\python.exe benchmarks/run_scale.py --model reports/semantic-model.json --output reports/scale-results.json
```

Use an existing trained model and a new output path. The runner generates temporary fictional datasets of 100, 1,000, 10,000, and 100,000 calls. It screens worker and batch options on smaller datasets, then compares sequential execution with the best screened process configuration in each mode at 100,000 calls. It verifies every output in input order and removes the bulk files. See the [benchmark method and results](docs/architecture.md#full-scale-performance).

## VoiceGuard offline dashboard

Use the fictional 100-call hybrid audit from the earlier audit command and the JSON from the adversarial evaluator.

```powershell
.\.venv\Scripts\python.exe -m voice_safety generate-report reports/hybrid-audit.jsonl --output reports/voiceguard.html --benchmark benchmarks/results-step8.json --safety-summary reports/adversarial-evaluation.json --max-details 100
Invoke-Item reports/voiceguard.html
```

The report opens directly from disk. Both summary flags are optional. The output path must be new. All valid audit rows contribute to charts, and search and filters cover the first embedded calls in input order. Use `--max-details 0` for an aggregate-only report or select up to 500 calls. `generate-report` returns 1 when malformed rows were skipped and writes their count into the report. Use fictional input for demonstrations.

## Run in Docker

```powershell
docker build -t voice-safety:step8 .
docker run --rm --network none voice-safety:step8 smoke
$policyPath = (Resolve-Path configs).Path
$samplePath = (Resolve-Path data/sample/transcripts.jsonl).Path
$modelPath = (Resolve-Path reports/semantic-model.json).Path
docker run --rm --network none --mount "type=bind,source=$policyPath,target=/fixtures/configs,readonly" --mount "type=bind,source=$samplePath,target=/fixtures/transcripts.jsonl,readonly" --mount "type=bind,source=$modelPath,target=/fixtures/model.json,readonly" voice-safety:step8 audit-transcripts /fixtures/transcripts.jsonl --policy /fixtures/configs/baseline.yaml --semantic-model /fixtures/model.json --output /tmp/audit.jsonl --trust-fixtures
```

Dependency installation and image builds may need network access. The offline sample command reuses an existing trained model, writes the audit inside the temporary container, and prints aggregate counts to the host. Omit the model mount and `--semantic-model` for a deterministic-only audit.

See the [proposed architecture](docs/architecture.md), [submission outline](SUBMISSION.md), and [AI assistance log](docs/ai_assistance_log.md).
