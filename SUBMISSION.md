# Yubi Engineering Campus Challenge — Problem 4

## Problem Definition

Audit autonomous AI voice agents handling 100,000 daily calls for policy violations and safety breaches.

## Solution Approach with Use Case

The synthetic generator produces versioned call transcripts plus separate evaluation labels. A premature-disclosure example records a sensitive disclosure before identity verification and passes structural validation for a future audit.

## User Interface Design

The CLI provides `smoke`, `generate-dataset`, and `validate-transcripts`. Strict validation stops at the first invalid line. Tolerant validation reports every invalid line and a final count.

## System Architecture & Technical Approach

The JSONL reader validates one bounded UTF-8 line at a time. Future stages will use versioned policy configuration and bounded concurrency across calls.

## Invariants, Concurrency & Edge Conditions

Version 1 requires unique identifiers, timezone-aware timestamps, and a contiguous chronological timeline. The reader reports malformed input and repeated call IDs. Structured event labels require independent authentication. Semantic findings cannot override hard violations.

## Empirical Benchmarks & Performance Metrics

On Windows with Python 3.12.6, 10,000 synthetic calls took a median 1.572 seconds to generate and 0.732 seconds to ingest across three runs. Final sample runtime, including policy evaluation, remains to be measured against the 180-second limit.

## Trade-Off Analysis & Scalability Limits

Exact per-stream duplicate detection stores one ID per valid call, while the byte cap bounds per-record work. Peak load, worker count, and end-to-end limits remain to be measured.

## AI Assistance Audit Log

Track contributions, errors, and corrections in the [AI assistance log](docs/ai_assistance_log.md).
