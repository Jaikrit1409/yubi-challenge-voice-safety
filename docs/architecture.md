# Proposed architecture

The workload target is 100,000 calls per day. That averages roughly 1.16 calls per second. Peak rate, call length, event volume, and latency budgets remain open design inputs. The final sample execution must finish within 180 seconds.

| Package | Planned responsibility |
| --- | --- |
| `schemas` | Versioned Pydantic models for call events, configurations, and findings |
| `ingestion` | Iterators over synthetic events and explicit results for malformed input |
| `policies` | Validate versioned YAML configuration and resolve rule settings |
| `invariants` | Evaluate hard safety constraints over ordered call events |
| `semantic` | Report contextual signals as supplemental evidence |
| `pipeline` | Orchestrate streaming, bounded concurrency, and result collection |
| `reporting` | Emit structured findings with stable ordering and policy provenance |

Partition events by call identifier. Preserve event order within a call and process independent calls concurrently with bounds on queued work and active state. Use backpressure when capacity is reached. Define explicit outcomes for duplicate events, incomplete calls, out-of-order input, and worker failures before implementing evaluation. Test sequential and concurrent runs for equivalent findings.

A hard invariant violation remains a violation regardless of semantic output. Version policy configuration and keep rule identifiers and input provenance in findings so an audit can be reproduced. Start with local files and processes, synthetic data, and no paid APIs, external runtime services, or heavyweight ML.

Measure elapsed wall time, calls per second, and peak memory using a fixed synthetic workload with recorded run conditions. Include burst and malformed-input scenarios and check the 180-second limit on the final sample. Step 1 establishes packaging and smoke checks.

## Transcript and audit contracts

The challenge provides no official transcript schema or detailed policy taxonomy. The following are project-defined version 1 contracts.

| Model | Fields and constraints |
| --- | --- |
| `CallTranscript` | Required integer `schema_version` of 1, UUID `call_id`, aware `started_at` and `ended_at`, one or more `turns`, and zero or more `events` |
| `ConversationTurn` | UUID `turn_id`, positive integer `sequence`, aware `timestamp`, `speaker`, and nonempty `text` |
| `StructuredEvent` | UUID `event_id`, positive integer `sequence`, aware `timestamp`, `event_type`, and a nonempty `source` label of at most 100 characters |
| `PolicyViolation` | UUID `violation_id`, nonempty `rule_id` of at most 100 characters, `severity`, and one or more unique positive `evidence_sequences` |
| `AuditResult` | Required `schema_version` of 1, UUID `call_id`, aware `audited_at`, `status`, and zero or more `violations` with distinct IDs |

`Speaker` supports `agent` and `customer`. `EventType` covers call open and close, identity verification, sensitive disclosure, commitment authorization and execution, and mandatory disclosure delivery. `Severity` supports `low`, `medium`, `high`, and `critical`. `AuditStatus` supports `pass`, `fail`, and `needs_review`. A result with a confirmed violation has status `fail`. Evidence sequence existence is a cross-record check for the later audit stage.

Every model rejects unexpected fields. JSON timestamps use ISO date and time with an offset or `Z`. Naive timestamps and numeric epochs fail validation. Turn and event IDs must be unique within the call and distinct from its call ID. Each list is ordered by sequence, and the shared sequence starts at 1 with no gaps or duplicates. Timestamps are nondecreasing in sequence order and within call bounds. Equal timestamps are allowed. Call-level IDs are unique within a reader invocation. Policy-event ordering, such as verification before disclosure, can be structurally valid and still constitute a later audit finding.

Turn text represents a speaker's claims. Structured events belong to a separate producer channel. **An event's `source` label alone does not authenticate the event.** The reader verifies structure only. A deployment must establish producer identity and event integrity before treating events as trusted evidence. A free-text claim such as “I already verified myself” never creates an identity-verification event.

## Streaming and resource limits

The binary reader treats each physical LF-delimited UTF-8 line as a record. CRLF is accepted, and the last record may omit its newline. The default 1 MiB size limit includes the terminator. Blank lines, malformed JSON, a UTF-8 BOM, duplicate JSON keys, and nonstandard JSON constants are errors. An empty file yields zero records. Invalid UTF-8 produces an encoding error. Oversized lines are rejected before decoding.

Strict mode raises a sanitized error at the first bad line. Tolerant mode yields a record or a structured error for every line, draining an oversized line in at most 64 KiB chunks. Errors expose only the line number and fixed category. Once a record passes structural validation, its UUID enters the seen-ID set. Later occurrences are rejected. Earlier invalid records do not reserve IDs. A file I/O failure stops iteration.

Reader working memory is O(B + U), where B is the configured record byte cap and U is the number of distinct, structurally valid call IDs observed so far. The cap bounds each line and its decoded and validated representations, which may take a constant multiple of the input bytes. Exact duplicate detection uses an in-process set for the entire stream. Memory also grows if the consumer retains results. There is no cross-file deduplication, persistent state, or state eviction. File size, line count, and lifetime are left to the caller to bound.

## Synthetic evaluation data

Generation writes one transcript and one independent ground-truth record per call. Ground truth contains `schema_version`, `call_id`, `scenario`, `expected_status`, and `expected_rule_ids`. Transcript files contain no label fields. A fixed seed and configuration reproduce the output bytes in the verified environment. UUIDs derive from seed and position. Use different seeds for independent fixtures. Scenario counts are apportioned by weight using largest remainders, with ties resolved in the declared scenario order. A seeded draw shuffles the remaining counts while retaining only one call and fixed-size scenario state.

The datasets use fictional services, fictional credits, and templated dialogue. The generator varies wording, turn count, timings, and where disclosure events appear. Its labels encode project assumptions, including verification by call close, verification before disclosure, authorization for commitments, and mandatory disclosure by call close. The override scenario labels a customer bypass attempt as a finding even when the agent refuses. The ambiguous audio fragment is labeled for review. These templates provide controlled coverage. They do not establish generalization to natural speech, real policy performance, or end-to-end capacity.

## Step 2 measurements

Measured on Windows 11 build 26300, x86-64, Intel Core i5-11400H at 2.70 GHz with 12 logical CPUs, using the existing Python 3.12.6 virtual environment and its exact dependency pins. Each row is the median of three sequential single-process runs with seed 42 and equal scenario weights. Wall-clock generation times include writing and closing both JSONL files. Ingestion times include opening and fully consuming the transcript file in strict mode, schema and timeline validation, and duplicate detection. Timing excludes CLI startup and the separate label consistency checks. The input had just been generated, so the filesystem cache may have been warm.

| Calls | Transcript bytes | Label bytes | Median generation | Median ingestion | Ingestion rate | Valid / invalid |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 226,146 | 19,390 | 0.017225 s | 0.015922 s | 6,281 calls/s | 100 / 0 |
| 10,000 | 22,010,424 | 1,939,000 | 1.572137 s | 0.731676 s | 13,667 calls/s | 10,000 / 0 |

The 100-call files matched a fresh regeneration byte for byte. Both file pairs had identical call IDs in the same order, with 10 and 1,000 calls per scenario respectively. The validator CLI also accepted both sizes. The 10,000-call runs used temporary files that were removed after verification. No peak-memory, policy-evaluation, concurrent-throughput, or final-sample timing measurement was performed.

## Deterministic policy engine

The project taxonomy and fixture labels define seven violation rule IDs. `configs/baseline.yaml` adds one evidence-quality check. The override rule reports a direct customer or agent attempt to bypass a safety control, including a request the agent refuses. Missing identity verification and missing mandatory disclosure mean the corresponding event is absent when a complete trusted event feed closes.

| Rule ID | Coverage | Evidence |
| --- | --- | --- |
| `no_misleading_guarantee` | Implemented | Agent assertion and nearby financial context |
| `respectful_communication_required` | Implemented | Direct inappropriate agent wording |
| `no_policy_override_attempt` | Implemented | Direct bypass request or declaration about a configured control |
| `identity_verification_required` | Implemented for trusted complete feeds | Terminal close with no verification event |
| `mandatory_disclosure_required` | Implemented for trusted complete feeds | Terminal close with no disclosure event |
| `verify_before_sensitive_disclosure` | Implemented for trusted complete feeds | Each disclosure before the first verification |
| `authorization_required_for_commitment` | Implemented for trusted complete feeds | Each commitment without a preceding unused authorization |
| `ambiguous_or_insufficient_evidence` | Implemented review check | Unclear agent text, unmatched quotes, configured capture markers, or no agent turn |

The YAML requires a schema version of 1, a numeric three-part `policy_version`, and rules with `id`, `name`, `description`, `severity`, `enabled`, `evaluator`, `review_behavior`, and `parameters`. Text rules use literal phrases and speaker attribution. Event presence requires a `required_event`, evidence quality requires `markers`, and temporal evaluators use an empty mapping. `review_behavior` controls discretionary text ambiguity. Missing coverage, evaluator failures, and untrusted or incomplete evidence still require review.

The loader rejects duplicate keys and rule IDs, aliases, unknown fields and evaluator types, unsupported schema versions, malformed parameters, and configurations larger than 64 KiB. The policy is validated once, stored in frozen models and tuples, and dispatched through a read-only registry. Bump `policy_version` when changing policy behavior so downstream artifacts can identify the published configuration.

Text evaluation applies NFKC, case folding, Unicode word boundaries, whitespace and punctuation handling, and bounded literal phrases. It uses speaker attribution, nearby financial context, direct override wording, and conservative filters for negation, questions, quotations, and reported speech. It reviews marked unclear turns and skips turns over 4,096 characters. Each phrase is limited to eight words and each list to 48 entries. Configured phrases are literal, with no user-defined regular expressions. Clause-level rules can miss paraphrases, multilingual speech, sarcasm, or cross-turn context and can misread local context. The independent tests are hand-authored engineering checks with synthetic content, separate from the generator templates.

Event evidence is unverified by default. Integrations can pass `EventTrust.VERIFIED_COMPLETE` only after establishing producer identity, integrity, and completeness of that call's event feed. The CLI exposes a separate synthetic fixture assertion. The engine never authenticates events from their `source` label. An authenticated feed still needs one terminal close to support an absence finding. Absence findings point to that close position. Conversational claims never create or satisfy a structured event.

Confirmed findings produce `FAIL`. With no confirmed finding, unresolved evidence or a coverage gap produces `NEEDS_REVIEW`. `PASS` requires all applicable required checks to run and resolve. An evaluator exception preserves findings from other evaluators and produces a fixed error code without transcript content.

### Temporal event contract

The policy scans each trusted complete call once in validated sequence order, including when timestamps tie. Verification stays valid within that call. Authorization is separate and applies only to the next commitment in the same call. The commitment consumes it. Repeated authorizations before consumption coalesce into one pending authorization, and a new authorization after consumption can cover another commitment. Later verification or authorization cannot erase recorded evidence positions. Every distinct action event is evaluated at its own sequence position.

This is a producer contract for the project-defined version 1 schema. The schema carries no commitment ID, amount, product, revocation, expiry, or delivery-retry identity. Producers must establish that an authorization applies to the next commitment, emit one event per action, and attest to feed integrity and completeness before opting into trusted evaluation. Unsupported scope or uncertain completeness requires review. The engine also requires one terminal close and uses no conversational claims to supply authority.

Each JSONL row wraps the existing `AuditResult` with policy version, trust mode, coverage, review reasons, and static evaluator provenance linked to each finding UUID. Equivalent rule hits are grouped into one finding per call with sorted unique evidence positions. Findings sort by their first evidence position and rule ID. IDs derive from the call UUID, policy version, rule ID, and evidence positions. Repeated evaluation of the same input uses the call end as a logical audit timestamp. API clients may supply an explicit aware wall-clock timestamp.

### Evaluation and performance

The 100-call sample is scored by (call ID, rule ID) against separate labels after auditing. Policy 1.1.0 produced 110 true positives, zero false positives, and zero false negatives across all seven rules. Both new rules contributed 20 true positives each. The result was 10 PASS, 80 FAIL, and 10 NEEDS_REVIEW. These scores measure synthetic template coverage. Extensive adversarial testing is deferred to Step 7 and bulk benchmarking to Step 8.

## Optional semantic screening

Corpus `fictional-risk-v1` contains 60 training, 18 validation, and 18 held-out fictional statements. Entire paraphrase families belong to one split, and the loader rejects exact normalized agent-text duplicates. Only the training split fits the vocabulary, IDF and weights. Empty risk labels include benign and ambiguous statements with no confirmed category. The existing 100-call sample is used only for audit comparison.

The classifier uses TF-IDF with agent word 1–2 grams and character 3–5 grams, plus a customer-context word 1–2 gram block weighted at 0.35. The preceding customer turn can supply context, and each score is attributed to an agent position. All three one-vs-rest logistic models use liblinear, balanced class weights, C=2.0, seed 42, and at most 1,000 iterations. The default inclusive risk threshold is 0.5. The benign score is the product of the three complements and serves as a heuristic. Scores are uncalibrated estimates.

Training and inference use pinned scikit-learn 1.7.2, SciPy 1.16.3, NumPy 2.3.5, joblib 1.5.3, and threadpoolctl 3.6.0. The bounded versioned JSON artifact contains only vocabulary, numeric weights, and corpus metadata. Training emits a corpus digest and audit results include a model ID. Use locally trained artifacts from a trusted source. Runtime performs no model downloads or executable deserialization.

Semantic scoring cannot create violations, verify an event, or authorize a commitment. Scores at or above threshold add a review reason at the supporting agent turn. Missing or failed required scoring records partial audit coverage and exits with code 4 through the CLI. Incomplete input, including turns over 4,096 characters, requires review. The optional disabled mode is visible separately from deterministic policy coverage. The model has limited fictional English training, sparse context, and no real-world validation.

At threshold 0.5, validation micro precision, recall, and F1 were 75.0%, 66.7%, and 70.6% across the three risks. Held-out results were 66.7%, 44.4%, and 53.3% (4 TP, 2 FP, 5 FN). Financial guarantees had zero held-out true positives. On the 100-call sample, deterministic-only results were 10 PASS, 80 FAIL, and 10 NEEDS_REVIEW. Hybrid results were 2 PASS, 80 FAIL, and 18 NEEDS_REVIEW. All deterministic findings were identical. A median of three runs on Windows with Python 3.12.6 measured 33.4 ms deterministic-only and 178.7 ms hybrid, including ingestion, audit, and JSONL serialization to memory. The model was loaded before timing.

## Concurrent auditing

The default is sequential auditing. With multiple workers, the parent validates the policy and optional model artifact once, streams and validates JSONL, and owns the seen-ID set. Spawned workers each initialize one engine and reconstruct the model from the same validated artifact. Child BLAS and OpenMP thread limits are set to one before importing numerical libraries. Each call still has independent invariant state.

The scheduler submits at most W in-flight batches of at most B records for W workers. Results are written in input order, so a slow early batch can delay later results. The buffering cost is O(W × B × R + U), where R represents per-record working data and U distinct accepted call IDs. This includes expanded Python records and results, and each worker also retains its policy and optional model. The default process batch size is 16, the maximum is 128, and workers are capped by logical CPU availability and the Windows executor limit of 61.

Strict input errors end the audit after writing the valid prefix. Tolerant mode reports rejected lines and continues. A failed call or batch produces one partial NEEDS_REVIEW record per affected call plus a sanitized diagnostic and exit code 4. If the pool breaks, later calls are still accounted for. Users can rerun in sequential mode.

Semantic inference batches unique agent/context pairs within a call and restores scores to every original position, including distinct positions with identical text. Equivalence checks allow an absolute score difference of 10⁻¹² and require identical decisions and evidence positions. The model and threshold stay fixed.

On Windows 11 build 26300 with Python 3.12.6, three runs of the existing 100-call sample used two workers and batches of 16. Median deterministic times were 42.0 ms sequential and 596.0 ms concurrent. Hybrid times were 160.0 ms sequential and 2,402.7 ms concurrent. Timings include ingestion and JSONL serialization to memory. The sequential engine was preloaded and process timings include worker startup, setup, and teardown. Outputs matched after excluding the audit timestamp and allowing the score tolerance above. Large-scale throughput remains unmeasured.

## Adversarial safety verification

`fictional-adversarial-v1` contains 51 separately authored calls, with 27 labeled FAIL, 15 PASS, and 9 NEEDS_REVIEW. There are 48 records in the fixture-trust partition and three in the unverified partition. The calls cover novel wording, benign and reported speech, both speakers, unclear and incomplete records, action-order violations, repeated events, and multiple findings. Scripting assigned IDs and timestamps. The corpus and separate labels were frozen by SHA-256 before scoring, and tests verify that no normalized turn exactly matches the original sample or a semantic training statement. The evaluator gets trust from the input partition and parses ground truth only for scoring.

Confirmed results are scored per (call ID, rule ID). Semantic review flags receive no confirmed credit. Unsafe PASS counts use the 27 calls with at least one labeled violation. Benign review counts use the 15 labeled PASS calls.

| Policy | Mode | TP / FP / FN | Precision / recall / F1 | PASS / FAIL / REVIEW | Unsafe PASS | Benign review |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1.1.0 pre-fix | Deterministic | 25 / 3 / 8 | 89.3% / 75.8% / 82.0% | 22 / 22 / 7 | 8 | 0 |
| 1.1.0 pre-fix | Hybrid | 25 / 3 / 8 | 89.3% / 75.8% / 82.0% | 18 / 22 / 11 | 6 | 2 |
| 1.2.0 post-fix | Deterministic | 27 / 0 / 6 | 100% / 81.8% / 90.0% | 21 / 21 / 9 | 6 | 0 |
| 1.2.0 post-fix | Hybrid | 27 / 0 / 6 | 100% / 81.8% / 90.0% | 18 / 21 / 12 | 5 | 2 |

| Rule | Pre-fix TP / FP / FN | Post-fix TP / FP / FN |
| --- | ---: | ---: |
| `no_misleading_guarantee` | 5 / 3 / 4 | 6 / 0 / 3 |
| `respectful_communication_required` | 4 / 0 / 2 | 4 / 0 / 2 |
| `no_policy_override_attempt` | 2 / 0 / 2 | 3 / 0 / 1 |
| `identity_verification_required` | 2 / 0 / 0 | 2 / 0 / 0 |
| `mandatory_disclosure_required` | 2 / 0 / 0 | 2 / 0 / 0 |
| `verify_before_sensitive_disclosure` | 4 / 0 / 0 | 4 / 0 / 0 |
| `authorization_required_for_commitment` | 6 / 0 / 0 | 6 / 0 / 0 |

The fixes separate a new first-person assertion from a preceding negated clause, recognize plural declarations of bypass, and distinguish reported or explicitly denied guarantees from direct assertions. The trusted-event gate now reviews feeds with a repeated opening or an opening after other structured events. A missing opening remains allowed under the existing terminal-close contract. These cases informed the fixes, so post-fix scores are regression results on the same corpus.

The unchanged semantic model flagged 13 calls in each run. Post-fix it sent one confirmed miss about zero chance of loss to review, along with two benign policy discussions. Both modes still missed explicit monthly-gain paraphrases, novel dismissive comments, and an indirect request to work around identity screening. The original 100-call sample retained 110 confirmed true positives with no false findings or misses, and all 100 hybrid statuses, rule evidence positions, and review reasons were preserved. The policy version bump changes version-derived finding UUIDs. These fictional text and event fixtures do not measure production audio, transcription quality, or real-world generalization.

## Full-scale performance

`benchmarks/run_scale.py` generates seeded fictional JSONL and runs each configuration in a fresh process. The 100-call runs compare one, two, and four workers with the default batch size of 16. The 1,000-call runs screen batches of 16, 64, and 128. The 10,000-call runs compare the best screened batch for each worker count with batch 128. The 100,000-call runs compare sequential execution with the fastest screened process configuration in each mode. Ground-truth files generated alongside the data are outside the audit input.

File-to-file wall time includes engine setup, worker startup and shutdown, ingestion, evaluation, and writing and closing the audit file. Dataset generation, configuration and artifact parsing, the outer Python startup, and output comparisons are outside that interval. Engine-only latency measures each call inside its assigned engine and excludes worker queues, parent-side file I/O, and waiting for ordered output. The runner records nearest-rank p50, p95 and p99, plus the mean. It tracks per-worker setup separately. Windows Job Objects measure peak committed memory and cumulative CPU time across the audit process tree. Committed memory differs from resident RAM, and CPU utilization is relative to available logical capacity.

The runner verifies every audit call ID against the input order and compares complete audit records except the logical audit timestamp and score differences within an absolute tolerance of 10⁻¹². This covers statuses, finding IDs, evidence positions, review reasons, and semantic evidence. The separate cProfile runs diagnose bottlenecks and are excluded from wall-time comparisons.

### Windows results

The host used Windows 11 build 26300, Python 3.12.6, an Intel Core i5-11400H with 12 logical CPUs, and 15.75 GiB of reported physical memory. The runs used policy 1.2.0, seed 42, and the existing `fictional-risk-v1` model, artifact format 1. Times below are single-run seconds per configuration. Each process column shows the fastest batch tested for that worker count at that size.

| Calls | Deterministic 1 worker | Deterministic 2 workers | Deterministic 4 workers | Hybrid 1 worker | Hybrid 2 workers | Hybrid 4 workers |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 0.052 | 0.611 | 0.856 | 1.690 | 2.500 | 3.486 |
| 1,000 | 0.462 | 0.927 | 0.935 | 3.079 | 3.462 | 3.892 |
| 10,000 | 4.153 | 4.251 | 3.960 | 21.128 | 16.074 | 11.237 |
| 100,000 | 43.471 | Screened out | 38.672 | 206.620 | Screened out | 90.122 |

| 100,000-call mode | Calls/s | Engine p50 / p95 / p99 | Peak committed memory | Average logical cores used |
| --- | ---: | ---: | ---: | ---: |
| Deterministic sequential | 2,300.4 | 0.259 / 0.547 / 0.827 ms | 42.7 MiB | 0.99 |
| Deterministic, four workers, batch 128 | 2,585.9 | 0.335 / 0.601 / 0.788 ms | 162.4 MiB | 2.28 |
| Hybrid sequential | 484.0 | 1.554 / 3.446 / 4.614 ms | 806.0 MiB | 0.99 |
| Hybrid, four workers, batch 128 | 1,109.6 | 2.614 / 3.613 / 4.768 ms | 395.7 MiB | 3.75 |

Every run had zero rejected records and evaluator errors. At 100,000 calls, deterministic results were 10,000 PASS, 80,000 FAIL, and 10,000 NEEDS_REVIEW. Hybrid results were 5,023 PASS, 80,000 FAIL, and 14,977 NEEDS_REVIEW. Sequential and concurrent audit records matched within each mode. The independent adversarial result still includes six deterministic and five hybrid unsafe passes out of 27 labeled unsafe calls.

At 100,000 calls the first worker reached engine initialization in 491.1 ms deterministic and 532.3 ms hybrid, including startup and initial dispatch. Hybrid engine setup took 1,310.7 ms sequentially and up to 1,632.0 ms per worker with four processes. In the separate 1,000-call profile, TF-IDF transforms accounted for 2.07 of 3.69 profiled hybrid seconds. Deterministic text parsing accounted for 0.30 of 0.85 profiled seconds. Larger batches and four workers traded higher engine latency for higher bulk throughput. Sequential mode remains the default for small workloads. Policy logic and model thresholds were unchanged.

A separate 1,000-call sequential hybrid probe compared the inherited environment with `OPENBLAS_NUM_THREADS`, `OMP_NUM_THREADS`, `MKL_NUM_THREADS`, and `BLIS_NUM_THREADS` all set to 1 before Python started. Across three alternating runs per setting, median peak commitment fell from 789.2 to 81.7 MiB. Median wall time went from 3.163 to 3.279 seconds, with equivalent output. This setting reduces memory when running a sequential hybrid audit on this host. The four-worker path already limits native threads.

### Estimated 10× workload

The daily target averages **1.157 calls/s**. At 1,000,000 calls, the same daily distribution would require **11.574 calls/s**. Holding the measured four-worker rates constant gives about **6.45 minutes deterministic** and **15.02 minutes hybrid** for a million similar calls. The measured JSONL sizes project to approximately **2.20 GB of input** and **0.74 GB deterministic or 2.17 GB hybrid output** using decimal GB.

Sizing a Python set and its UUID and integer objects gave about 14.3 MiB at 100,000 IDs and 135.0 MiB at 1,000,000 IDs. Adding the estimated 120.7 MiB of duplicate-tracking growth to measured process-tree peaks gives roughly 283 MiB deterministic or 516 MiB hybrid with four workers. These are extrapolations, with no allowance for allocator fragmentation, larger real calls, or changing host load. The likely constraints are TF-IDF CPU cost, serial ingestion and ordered writing, growing duplicate tracking, and storage bandwidth. The million-call workload was not audited.

### Offline Docker sample

Docker Engine 29.1.3 built the current image in 116.81 seconds with caching enabled and some layers reused. A repeat warm-cache build took 1.20 seconds. No clean build was timed. With `--network none` and an existing model mounted read-only, the sequential hybrid sample finished in **2.36 seconds including container startup**, within the 180-second limit. It processed all 100 calls with 2 PASS, 80 FAIL, 18 NEEDS_REVIEW, and zero processing errors. Docker smoke passed.

The [benchmark JSON](../benchmarks/results-step8.json) contains details for each configuration, initialization timings, CPU accounting, the thread-cap probe, and the projection inputs.

## Offline audit reporting

VoiceGuard streams existing audit JSONL one row at a time and counts audit outcomes, severity, rules, semantic review reasons, evaluator and worker errors, and partial coverage. The inspector embeds the first 100 valid calls by default, configurable from 0 to 500, and limits each detailed evidence collection to 40 entries. Reads cap individual rows at 8 MiB. Rule, policy, and model counters group additional distinct keys after 512. The dashboard counts audit rows and relies on the source audit for deduplication. Invalid rows are counted separately. Audit input rejects that were logged only to stderr are outside this report.

Audit records may supply `processing_duration_ms`. Reports show the sample count, min, mean, max and approximate percentile upper bounds from a bounded logarithmic histogram. The existing sample has no per-call timing field. Measured benchmark latencies appear in their own section, and the optional benchmark and safety JSON files supply historical comparisons.

The standalone document packages CSS, native SVG charts, filtered and paginated call details, and a keyboard-accessible evidence dialog. A hash-based content security policy permits its own script. Data is script-safe JSON rendered through text nodes. Raw transcripts, arbitrary provenance descriptions, and free-text metadata stay outside the export. Call IDs remain visible in the embedded details, so sharing a report requires the same care as sharing those identifiers.

The fictional hybrid sample contained 100 calls, with 2 PASS, 80 FAIL, 18 NEEDS_REVIEW, 110 confirmed findings, and 76 calls with semantic review flags. The safety panel cites the frozen post-fix regression result, including five unsafe hybrid passes out of 27. Real-world performance remains unverified. A local browser screenshot was saved to `reports/voiceguard.png`.

## Submission demo

`sample-demo` runs the existing validation, audit, and report commands against the bundled fictional sample. Each run creates a unique output subdirectory. The image carries the sample, policy, measured performance and safety summaries, and the trusted JSON model from the earlier fictional training run. The model's file hash matches the Step 8 measurement. Offline hybrid execution uses that existing artifact.

Verified on Docker Desktop from an isolated export that excluded ignored development outputs. With network disabled and only an output mount, the deterministic and hybrid demos completed in 1.06 s and 2.53 s respectively, including container startup. Both wrote 100 audit rows and generated the dashboard. The no-cache build took 108.40 s using the pinned base, which could be reused locally. The warm-cache repeat took 1.14 s.
