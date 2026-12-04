import subprocess
import sys
from pathlib import Path


def test_module_entry_point():
    result = subprocess.run(
        [sys.executable, "-m", "voice_safety", "smoke"],
        cwd=Path(__file__).resolve().parent,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )

    assert result.stdout == "voice-safety smoke: OK\n"
    assert result.stderr == ""
