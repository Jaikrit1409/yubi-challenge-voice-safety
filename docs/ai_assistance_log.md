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
