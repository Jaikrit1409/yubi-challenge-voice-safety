# Yubi Engineering Campus Challenge — Problem 4

## Problem Definition

Audit autonomous AI voice agents handling 100,000 daily calls for policy violations and safety breaches.

## Solution Approach with Use Case

The synthetic generator produces versioned call transcripts and separate evaluation labels. The auditor records rule IDs and evidence positions for agent guarantees and for structured events such as disclosure before verification.

## User Interface Design

The CLI generates and validates transcripts, trains an optional local model, and streams JSONL findings. VoiceGuard exports a standalone offline dashboard with audit-wide charts, bounded call search, evidence positions, and benchmark and safety results. Transcript text stays outside the export.

## System Architecture & Technical Approach

The JSONL reader validates one bounded UTF-8 line at a time. A YAML policy dispatches text and trusted-event checks. Optional process workers audit bounded batches while the parent preserves input order and same-file duplicate detection.

## Invariants, Concurrency & Edge Conditions

Version 1 requires unique IDs, aware timestamps, and a contiguous chronological timeline. Temporal checks use only trusted complete event streams. Verification persists within a call, while authorization applies to one subsequent commitment. Confirmed findings take precedence over review.

## Empirical Benchmarks & Performance Metrics

The 100-call sample retained all 110 labeled violations with zero false positives. On 51 separately authored fictional calls, confirmed F1 rose from 82.0% to 90.0% after fixes. On that same set, deterministic and hybrid audits still marked six and five unsafe calls PASS, respectively. At 100,000 synthetic calls, four workers with batch 128 audited deterministic input in 38.67 seconds and hybrid input in 90.12 seconds, with outputs equivalent to sequential audits. The offline Docker sample took 2.36 seconds against the 180-second limit.

## Trade-Off Analysis & Scalability Limits

Exact duplicate detection stores one ID per valid call. Bounded worker batches limit in-flight records. Sequential mode stays the default because process startup and data transfer can dominate small audits.

## AI Assistance Audit Log

Track contributions, errors, and corrections in the [AI assistance log](docs/ai_assistance_log.md).
