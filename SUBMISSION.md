# VoiceGuard — Yubi Engineering Campus Challenge

**Problem 4 — AI Voice Agent Safety & Invariant Verification**

- Candidate name: **Jaikrit Singh Khichi**
- Institution: **VIT Bhopal University**
- Roll number: **23BSA10009**
- Repository URL: [GitHub repository](https://github.com/Jaikrit1409/yubi-challenge-voice-safety)
- Frozen commit: The authoritative SHA of the reviewed commit will accompany the external submission.

## Problem Definition

Audit 100,000 daily voice-agent calls for misleading guarantees, inappropriate communication, override attempts, and unsafe disclosures or commitments. Reviewers need reproducible evidence and a way to distinguish confirmed issues from uncertain cases.

## Solution Approach with Use Case

Streaming validation feeds seven deterministic rules and an optional semantic classifier. If an agent discloses sensitive information before verification, the audit points to the disclosure position. TF-IDF and logistic regression add advisory language-risk signals. Deterministic findings take precedence. The classifier never clears a finding or supplies authorization.

## User Interface Design

The CLI validates transcripts and generates audit JSONL. A one-command sample demo also exports VoiceGuard, a standalone dashboard with aggregate charts, bounded search, evidence positions, and review reasons. The HTML omits raw transcripts and needs no backend.

## System Architecture & Technical Approach

Pydantic validates versioned records and safe YAML defines policy. The parent validates and deduplicates records, dispatches bounded batches to spawned processes when requested, and writes results in input order. Sequential mode is the default for small workloads. Dependencies and the Docker base are pinned.

## Invariants, Concurrency & Edge Conditions

Verification persists within a call. A preceding authorization is consumed by the next commitment, and repeated unconsumed grants coalesce. Later evidence cannot erase prior findings. Missing or untrusted telemetry requires review when a check depends on it. Trusted fictional events do not provide production authentication. Strict ingestion preserves the valid prefix. A worker failure produces a partial review record and a nonzero exit.

## Empirical Benchmarks & Performance Metrics

On Windows 11, Python 3.12.6, and an Intel i5-11400H with 12 logical CPUs, sequential 100,000-call audits took 43.47 s deterministic and 206.62 s hybrid. Four workers with batch size 128 reduced those to 38.67 s (2,585.9 calls/s) and 90.12 s (1,109.6 calls/s), with equivalent output.

The README's single PowerShell command completed the Docker build and full hybrid demo in **97.50 seconds**, within the 180-second limit. The build used `--no-cache` and reused locally available pinned base layers. The demo ran with networking disabled and produced an audit and HTML dashboard for all 100 calls. A run that must download the base was not timed. Earlier execution-only measurements were 1.06 s deterministic and 2.53 s hybrid, including container startup.

Rule-level F1 was 100% on the original fictional sample. On 51 separately authored fictional calls frozen before scoring, F1 rose from 82% to 90% after fixes informed by those cases. The post-fix score is a regression result. Hybrid still passed 5 of 27 labeled unsafe calls, and deterministic mode passed 6. Held-out semantic F1 was 53.3%, with 44.4% recall.

## Trade-Off Analysis & Scalability Limits

The daily target averages 1.157 calls/s. Linear projections for one million similar calls are 6.45 minutes deterministic and 15.02 minutes hybrid. These estimates assume similar input sizes and available resources. TF-IDF transforms, ordered output, and growing duplicate-ID storage constrain scaling. Fictional fixtures do not establish production throughput or accuracy. Real-world generalization remains unverified, and PASS does not guarantee safety.

## AI Assistance Audit Log

Codex assisted with architecture, implementation, tests, and documentation. A focused regression exposed an overly broad reported-speech guard that misread a pricing use of “quote.” Narrowing its scope restored the adjacent assertion and passed the regression suite. The [AI assistance log](docs/ai_assistance_log.md) records the diagnosis and verification.
