"""Command-line entry points for the validation framework."""

import argparse
from collections.abc import Sequence

import yaml
from pydantic import BaseModel


class SmokePayload(BaseModel):
    ready: bool


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AI voice agent safety validation")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("smoke", help="Check that the runtime dependencies work")
    parser.parse_args(argv)

    payload = SmokePayload.model_validate(yaml.safe_load("ready: true"), strict=True)
    if payload.ready:
        print("voice-safety smoke: OK")
        return 0

    parser.exit(1, "voice-safety smoke: readiness check failed\n")
