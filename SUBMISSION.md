# Yubi Engineering Campus Challenge — Problem 4

## Problem Definition

Audit autonomous AI voice agents handling 100,000 daily calls for policy violations and safety breaches.

## Solution Approach with Use Case

The synthetic generator produces versioned call transcripts and separate evaluation labels. A supported example is an agent guaranteeing investment returns. The baseline records the responsible rule and evidence position. A premature-disclosure example awaits the temporal invariant evaluator.

## User Interface Design

The CLI provides `smoke`, `generate-dataset`, `validate-transcripts`, and `audit-transcripts`. Audit emits JSONL findings and aggregate counts. Strict mode stops at the first invalid line. Tolerant mode reports rejected lines and continues.

## System Architecture & Technical Approach

The JSONL reader validates one bounded UTF-8 line at a time. A validated YAML policy dispatches independent literal text and trusted-event checks. The audit streams results with stable evidence ordering while keeping evaluation labels separate.

## Invariants, Concurrency & Edge Conditions

Version 1 requires unique IDs, aware timestamps, and a contiguous chronological timeline. Structured event source labels do not authenticate evidence. Confirmed findings take precedence over review. Coverage is partial while verification-before-disclosure and authorization-before-commitment are deferred.

## Empirical Benchmarks & Performance Metrics

On the 100-call synthetic sample, the baseline found all 70 labeled instances of implemented violations. Including deferred rules, recall was 63.64% and F1 was 77.78%. These results measure template coverage. Bulk benchmarking and the final 180-second verification are deferred.

## Trade-Off Analysis & Scalability Limits

Exact duplicate detection stores one ID per valid call. Bounded literal patterns offer predictable execution and limited language coverage. Peak load, concurrency, and complete policy execution remain to be measured.

## AI Assistance Audit Log

Track contributions, errors, and corrections in the [AI assistance log](docs/ai_assistance_log.md).
