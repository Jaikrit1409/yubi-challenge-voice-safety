# Yubi Engineering Campus Challenge — Problem 4

## Problem Definition

Audit autonomous AI voice agents handling 100,000 daily calls for policy violations and safety breaches.

## Solution Approach with Use Case

The synthetic generator produces versioned call transcripts and separate evaluation labels. The auditor records rule IDs and evidence positions for agent guarantees and for structured events such as disclosure before verification.

## User Interface Design

The CLI provides `smoke`, `generate-dataset`, `validate-transcripts`, and `audit-transcripts`. Audit emits JSONL findings and aggregate counts. Strict mode stops at the first invalid line. Tolerant mode reports rejected lines and continues.

## System Architecture & Technical Approach

The JSONL reader validates one bounded UTF-8 line at a time. A validated YAML policy dispatches independent literal text and trusted-event checks. The audit streams results with stable evidence ordering while keeping evaluation labels separate.

## Invariants, Concurrency & Edge Conditions

Version 1 requires unique IDs, aware timestamps, and a contiguous chronological timeline. Temporal checks use only trusted complete event streams. Verification persists within a call, while authorization applies to one subsequent commitment. Confirmed findings take precedence over review.

## Empirical Benchmarks & Performance Metrics

On the 100-call synthetic sample, all seven rules produced 110 true positives, zero false positives, and zero false negatives. Precision, recall, and F1 were 100% on these templates. Ten calls passed, 80 failed, and 10 required review. Bulk benchmarking and final timing verification are deferred.

## Trade-Off Analysis & Scalability Limits

Exact duplicate detection stores one ID per valid call. Bounded literal patterns offer predictable execution and limited language coverage. Peak load, concurrency, and complete policy execution remain to be measured.

## AI Assistance Audit Log

Track contributions, errors, and corrections in the [AI assistance log](docs/ai_assistance_log.md).
