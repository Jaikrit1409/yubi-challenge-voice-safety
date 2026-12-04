import json
import subprocess
import sys
from pathlib import Path


def test_sample_demo_is_complete_and_keeps_existing_outputs(tmp_path):
    project = Path(__file__).resolve().parents[2]
    command = [
        sys.executable, "-m", "voice_safety", "sample-demo", "--output-dir", str(tmp_path),
    ]
    completed = subprocess.run(command, cwd=project, capture_output=True, text=True, timeout=30, check=True)
    repeated = subprocess.run(command, cwd=project, capture_output=True, text=True, timeout=30, check=True)
    first, second = [json.loads(result.stdout.splitlines()[-1]) for result in (completed, repeated)]
    first_audit, second_audit = Path(first["audit"]), Path(second["audit"])
    assert first_audit.parent != second_audit.parent
    assert first_audit.read_bytes() == second_audit.read_bytes()
    assert len(first_audit.read_bytes().splitlines()) == 100
    assert "VoiceGuard" in Path(first["dashboard"]).read_text(encoding="utf-8")
