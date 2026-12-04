# Yubi Engineering Campus Challenge

Problem 4 — foundation for auditing AI voice agents against safety policies and invariants.

## Run locally on Windows

From the repository root, use the existing Python 3.12 virtual environment directly.

```powershell
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements-dev.txt
.\.venv\Scripts\python.exe -m pip install --no-build-isolation --no-deps -e .
.\scripts\smoke.cmd
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m pip check
```

The smoke command validates a fixed in-memory YAML value with Pydantic and prints `voice-safety smoke: OK`. You can also run it with `.\.venv\Scripts\python.exe -m voice_safety smoke`.

## Run in Docker

```powershell
docker build -t voice-safety:step1 .
docker run --rm --network none voice-safety:step1 smoke
```

Dependency installation and image builds may need network access. Smoke execution is offline.

See the [proposed architecture](docs/architecture.md), [submission outline](SUBMISSION.md), and [AI assistance log](docs/ai_assistance_log.md).
