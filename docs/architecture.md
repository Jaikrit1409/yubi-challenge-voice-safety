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
