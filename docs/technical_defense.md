# VoiceGuard technical defense

## Architecture and safety

VoiceGuard separates transcript validation, rule evaluation, semantic review, and reporting. Streaming ingestion validates one bounded line, rejects malformed input, and tracks call UUIDs for duplicate detection. Text rules examine wording and speaker attribution. Temporal invariants use only events from a feed the caller has explicitly declared trusted and complete. The offline dashboard consumes sanitized audit data and shows full aggregates alongside a bounded inspector.

The temporal scan uses two independent states. Identity verification persists through the call. Authorization is a single pending grant consumed by the next commitment. Repeated grants before consumption coalesce, and later evidence cannot erase an earlier violation. A missing terminal close, repeated or late opening, or unverified source triggers review for affected event checks. Fixture trust is an explicit assumption for fictional inputs. The schema lacks issuer signatures, action IDs, scopes, amounts, expiry, and revocation.

A confirmed finding produces FAIL even when another check fails or requests review. With no findings, required errors, missing evidence, and semantic flags can produce NEEDS_REVIEW. PASS means the evaluated checks found no violation. The semantic classifier never authenticates evidence or grants permission.

## Modeling and concurrency

The local classifier uses TF-IDF over word and character n-grams, with a lower-weight preceding customer context block. Three one-vs-rest logistic regressions estimate separate risks. The fixed threshold is 0.5 and the seed is 42. Train, validation, and test splits separate manually grouped paraphrase families. The numeric JSON is loaded once per worker. Held-out F1 was 53.3% and recall 44.4%, with zero true positives for financial guarantees in that split. That measurement supports advisory use only.

CPU-bound Python rules can contend for the GIL in a threaded CPython process. Spawned workers have separate interpreters, so batch processing can use multiple cores. The parent reads and validates input, owns duplicate tracking, and writes ordered results. The number of in-flight batches is bounded by worker count. A slow early batch can delay later writes. Child native math threads are capped at one. A failed worker yields a partial NEEDS_REVIEW record for each affected call and exit code 4. Strict ingestion keeps the valid prefix. Tolerant ingestion reports rejected lines and continues.

## Measurement and limits

Seeded file-to-file benchmarks covered 100, 1,000, 10,000, and 100,000 fictional calls. Measurements include engine setup, worker startup, ingestion, evaluation, serialization, and output closure. Engine-only latency was measured separately. Windows job accounting measured peak committed memory across the process tree. Equivalence checked call order, finding IDs, evidence, review reasons, and semantic scores within an absolute tolerance of 10⁻¹².

On Windows 11, Python 3.12.6, and an i5-11400H, four workers with batch size 128 took 38.67 s deterministic and 90.12 s hybrid for 100,000 calls. Sequential was faster on small files. Hybrid profiling pointed to TF-IDF transforms. Parent-side input and ordered output, the growing seen-ID set, and storage bandwidth also constrain scaling. At the measured rates a million similar calls would take an estimated 6.45 and 15.02 minutes respectively. These are projections on fictional data.

The separately authored adversarial corpus was frozen before the first evaluation. Post-fix F1 rose from 82% to 90% on the same corpus. Hybrid still passed 5 of 27 labeled unsafe calls, and deterministic mode passed 6. Production would require independently collected representative calls, authenticated sources, scoped authorization, privacy controls, explicit review and escalation handling, and peak-load verification.

## Likely interview questions

| Question | Answer |
| --- | --- |
| Why use rules and ML together? | Rules are auditable and can prove specific ordering violations under a defined event contract. The low-recall text model adds optional review signals for unfamiliar wording while leaving those proofs intact. |
| Does `source: verified` establish trust? | The label is data. Trust comes from the producer integration and a completeness decision. The fixture flag is only for the fictional feed. |
| What if a call uses one authorization twice? | The first commitment consumes it. The next commitment needs a fresh grant, and a late grant never fixes the first violation. |
| Why does parallelism hurt the small sample? | Windows worker startup, model initialization, pickling, and ordered IPC outweigh the small amount of work. The default is sequential. |
| What keeps memory bounded? | Record size and queued batches are capped, and report detail is sampled. The exact duplicate-ID set still grows with the number of unique calls. |
| What did Codex get wrong? | A reporting guard treated the pricing verb “quote” as reported speech across an independent assertion. A focused test exposed the miss. Narrowing the guard restored detection, and the focused and full suites passed. The audit log records the original evidence and correction. |
| What does 100% synthetic F1 prove? | It shows agreement on that fixture distribution. The held-out and adversarial results show clear coverage gaps, and real-world performance remains unverified. |
