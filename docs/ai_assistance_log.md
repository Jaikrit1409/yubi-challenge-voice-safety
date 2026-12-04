# AI assistance audit log

## 2026-12-04 — Repository foundation

- Codex inspected the Git status and existing virtual environment, confirmed Python 3.12.6, and used that minor version for packaging and Docker.
- Codex created the package structure, pinned dependencies, offline CLI smoke check, Windows launcher, automated tests, Dockerfile, architecture notes, and eight-section submission skeleton.
- The initial pip resolution returned no candidates for Pydantic. The retry used isolated pip, the explicit public PyPI index, and approved network access. That resolved the direct and transitive pins.
- The initial Docker digest lookup via PowerShell failed with a connection error. An approved request to Docker Hub retrieved the manifest digest for the pinned Linux base image.
- The first Docker probe found the Windows client but could not connect to the Linux engine. Starting Docker Desktop restored engine access.
- The editable install hit a sandbox permission error in pip's temporary build tracker. The approved retry installed the package successfully.
- The first pytest run failed while setting up the integration test because Codex used a temporary directory fixture that the Windows sandbox could not access. The test now launches from its existing directory, which still verifies discovery away from the repository root without creating temporary files.
- The rerun passed all four tests. Package imports, the Windows launcher, module and console entry points, and local dependency consistency checks passed. The Linux image built successfully, reported Python 3.12.16, and passed the smoke command with networking disabled.

## 2026-12-04 — Transcript schemas and synthetic data

- Codex added versioned transcript and audit models, bounded JSONL ingestion with sanitized errors, the fictional scenario generator, and CLI commands for generation and validation. The project-defined labels are stored in a separate evaluation file.
- Codex generated the reproducible 100-call sample, measured 100- and 10,000-call runs, cross-checked transcript IDs against ground truth, and cleaned up the temporary benchmark outputs. Both datasets passed structural validation with zero errors.
- The sandbox denied the initial Windows CIM hardware queries. Codex obtained the processor model from the Windows registry and confirmed the logical CPU count through the process environment. No RAM measurement is claimed.
- The final Git check showed that the Windows checkout can convert LF to CRLF. Codex pinned LF for sample JSONL files so a checkout preserves the generator's byte format.
- Codex added schema, ingestion, generator, and CLI coverage and preserved all Step 1 tests. The full suite passed 40 tests. The existing smoke checks and `pip check` passed without reinstalling dependencies.

## 2026-12-04 — Deterministic policy baseline

- Codex implemented the versioned policy format, constrained YAML reader, registry, text and trusted-event checks, streaming audit CLI, separate evaluation harness, and independently authored tests. The two temporal invariants carry explicit deferred reasons in each baseline result.
- An initial PowerShell inline policy check lost the path's Python string quotes and raised `NameError`. Passing the check through a PowerShell here-string verified policy 1.0.0 and its eight rules.
- The first test run found that “Guaranteed returns are a myth” produced a false positive. Codex added a plural denial case. The duplicate-ID test also emitted a YAML alias because it reused the nested parameter mapping. A deep copy now exercises duplicate rule-ID validation, with alias rejection tested separately.
- Codex measured the 100-call and 10,000-call runs under explicit synthetic fixture trust. The engine did not read labels. The separate scorer counted unsupported labels in full-policy recall. The rule design used knowledge of the templates, so the synthetic scores do not demonstrate generalization.
- The final suite passed 113 tests, including checks that malformed explicit YAML map and integer tags produce sanitized configuration errors. Local dependency and smoke checks passed. A fresh Docker rebuild passed offline smoke and audited the 100-call sample with the same aggregate statuses as the local run.
- After the verification scope changed, Codex consolidated Step 3 to 15 test functions and preserved the original 40 tests. The revised full suite passed 84 collected cases. The 100-call sample reproduced its original results. The earlier bulk run and Docker rebuild were not repeated.
- For subsequent steps, use focused tests during implementation and one full suite before completion. Use the existing sample for routine evaluation. Reserve extensive adversarial testing for Step 7 and bulk benchmarking for Step 8. Rebuild Docker when dependencies, packaging, or container configuration change.
## 2026-12-04 — Temporal safety invariants

- Codex implemented both temporal rules in policy 1.1.0 and updated the obsolete deferred-rule assertions. The seven new focused test functions cover sequence ordering, repeated events, late authorization and verification, trust, and call isolation.
- The focused run passed 49 cases and the single full run passed 93. The unchanged 100-call sample produced 110 true positives, zero false positives, and zero false negatives, with 10 PASS, 80 FAIL, and 10 NEEDS_REVIEW. No implementation or verification errors occurred. Docker and bulk benchmarking were skipped under the streamlined verification plan.

## 2026-12-04 — Lightweight semantic screening

- Codex authored the fictional family-split corpus, implemented deterministic training and data-only JSON inference, and added review-only semantic scoring with explicit coverage and sanitized errors. The 100-call sample and its labels were kept out of training.
- At the fixed 0.5 threshold, the held-out micro F1 was 53.3% and the financial category had zero true positives. The hybrid sample preserved all deterministic findings and moved eight passes to review. Codex repeated the small timing run without the focused tests running concurrently and reported those measurements.
- The single full run passed 101 tests. Local smoke, dependency, and Git checks passed. The rebuilt Docker image trained and audited the 100-call sample with networking disabled and reproduced the local status counts. No implementation or verification failures occurred.

## 2026-12-04 — Concurrent auditing

- Codex added bounded Windows-spawn workers and per-call semantic input deduplication. The parent retains ordered output and duplicate tracking, and a worker failure produces explicit review records. The existing model and thresholds were reused.
- The focused run passed 19 cases and the single full run passed 112. Dependency, smoke, and whitespace checks passed. No implementation or verification failures occurred. Injected worker failures produced the expected review records and exit code.
- Both modes matched on the existing 100-call sample. Two-worker audits were slower with startup included. No bulk run or Docker rebuild was performed.

## 2026-12-04 — Adversarial safety verification

- Codex authored 51 fictional calls and separate labels, froze the three evaluation inputs by SHA-256, and scored policy 1.1.0 before changing the engine. The labels and existing semantic model stayed fixed for the 1.2.0 run.
- The baseline produced three contextual false findings and missed two direct assertions after unrelated negation. It also passed two calls with ambiguous opening boundaries. Codex added clause-scope and event-boundary checks. The first focused run caught an overly broad reporting guard on a pricing use of “quote.” Narrowing the guard preserved the subsequent assertion, and the focused rerun passed 57 cases.
- The full suite passed 129 cases. The original sample preserved its status counts and hybrid evidence positions and review reasons. The same frozen adversarial set still had six unsafe deterministic passes and five unsafe hybrid passes. No bulk benchmark or Docker rebuild was performed.

## 2026-12-04 — Full-scale performance

- Codex added the seeded scale runner, ordered equivalence checks, per-call timing, and Windows process-tree resource accounting. The runner screened small workloads before the 100,000-call comparison. All tested configurations matched their sequential references and returned every accepted call.
- The hybrid profile identified TF-IDF transformations as the largest measured engine cost. Four workers with batches of 128 were the fastest screened large configuration. A separate thread-cap probe reduced sequential model memory commitment with a small wall-time cost. No production evaluator or model changes were made.
- The initial Docker status probe could not open the engine pipe inside the sandbox. The approved retry accessed the running engine. Bulk transcripts, labels, and audit logs were temporary and were cleaned up after measurement.
- The offline 100-call hybrid container run finished in 2.36 seconds. Codex recorded a 116.81-second cache-enabled initial build and a 1.20-second warm-cache repeat. No clean-build timing was performed.
- The single full suite passed 135 tests, including the new equivalence and latency-aggregation coverage. Dependency, smoke, and whitespace checks passed. The raw measurements and explicitly labeled projections are saved in `benchmarks/results-step8.json`.

## 2026-12-04 — VoiceGuard reporting

- Codex recovered the partial Step 9 work after the interrupted session. The aggregator, HTML renderer, template, stylesheet, and package-data configuration were present. Codex completed the browser interactions and CLI, capped aggregate group cardinality, and added five focused tests.
- The fictional demo was generated from the existing model and sample. A separate check matched the report's outcomes, rule counts, severity counts, coverage, errors, and semantic flags against the audit JSONL. Local Edge verified filtering, pagination, the evidence dialog, mobile width, and zero external page requests. The wheel contained all three dashboard assets.
- The focused reporting tests and the single full run passed, with 140 tests in the full suite. Dependency, smoke, and whitespace checks passed. The resumed implementation encountered no verification failures.

## 2026-12-04 — Final submission preparation

- Codex added the sample orchestrator, bundled the existing hash-verified fictional model and a projection of the measured safety summary, and completed the submission, project entry point, and technical defense guide. Original challenge guidelines and candidate details were unavailable in the checkout.
- The first sandboxed local demo validated all 100 transcripts but could not write inside its new output directory. Running with normal Windows filesystem permissions verified both local modes. An isolated Docker export contained no ignored artifacts, and both complete demos succeeded offline with only an output mount.
- The no-cache Docker build took 108.40 s and the warm-cache repeat took 1.14 s. Offline deterministic and hybrid workflows took 1.06 s and 2.53 s respectively, including container startup. The model and policy were reused without retraining or tuning.
- The final suite passed 141 tests. Dependency, smoke, whitespace, output-count, and repository hygiene checks passed. The finished submission still needs candidate details, a repository URL, and an approved final commit recorded in the external submission.

## 2026-12-04 — Submission metadata and combined timing

- Codex entered the supplied candidate metadata and verified the problem title, eight sections, word limit, and required files. An initial PowerShell-to-Python title check lost the literal em dash in transport. The corrected check used its Unicode escape and matched the UTF-8 document.
- The exact single command from the README completed its no-cache Docker build and network-disabled hybrid demo in 97.50 seconds. BuildKit reused locally available pinned base layers. All 100 calls were validated and audited, and the dashboard was generated. The prior regression result of 141 passing tests applies to the executable code, which was untouched during this check.
- The authoritative frozen SHA will accompany the external submission after review. No files were staged and no commit or push was made.
