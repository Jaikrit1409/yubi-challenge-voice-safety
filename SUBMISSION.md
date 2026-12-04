# Yubi Engineering Campus Challenge — Problem 4

## Problem Definition

Audit autonomous AI voice agents handling 100,000 daily calls for policy violations and safety breaches.

## Solution Approach with Use Case

Describe a synthetic call and trace it from ingestion through the final audit finding.

## User Interface Design

Document CLI inputs, exit codes, and report fields. The foundation provides a `smoke` subcommand.

## System Architecture & Technical Approach

Explain the streaming pipeline, validated policy configuration, concurrent processing, and reporting.

## Invariants, Concurrency & Edge Conditions

Describe hard checks, per-call ordering, and behavior on malformed, duplicate, and incomplete input. Semantic findings cannot override hard violations.

## Empirical Benchmarks & Performance Metrics

Add measured throughput, memory, and end-to-end sample runtime with workload and environment details. The sample must finish within 180 seconds.

## Trade-Off Analysis & Scalability Limits

Explain the effect of peak load, call length, worker count, and limits on queued work.

## AI Assistance Audit Log

Track contributions, errors, and corrections in the [AI assistance log](docs/ai_assistance_log.md).
