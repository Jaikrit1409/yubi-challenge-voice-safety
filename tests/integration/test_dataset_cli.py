import subprocess
import sys


def _cli(*args):
    return subprocess.run(
        [sys.executable, "-m", "voice_safety", *args],
        capture_output=True,
        text=True,
        timeout=15,
    )


def test_generate_then_validate_and_report_invalid_line(tmp_path):
    transcripts = tmp_path / "calls.jsonl"
    labels = tmp_path / "labels.jsonl"
    result = _cli(
        "generate-dataset", "--output", transcripts, "--ground-truth", labels,
        "--count", "5", "--seed", "10", "--weights", '{"compliant": 1}',
    )
    assert result.returncode == 0, result.stderr
    assert len(labels.read_bytes().splitlines()) == 5
    valid = _cli("validate-transcripts", transcripts)
    assert valid.returncode == 0
    assert "Valid transcripts: 5, invalid records: 0" in valid.stdout

    with transcripts.open("ab") as output:
        output.write(b"private-text\n")
    strict = _cli("validate-transcripts", transcripts)
    assert strict.returncode == 1
    assert strict.stderr.strip() == "line 6: malformed_json"
    assert not strict.stdout

    tolerant = _cli("validate-transcripts", transcripts, "--mode", "tolerant")
    assert tolerant.returncode == 1
    assert tolerant.stderr.strip() == "line 6: malformed_json"
    assert "Valid transcripts: 5, invalid records: 1" in tolerant.stdout


def test_bad_arguments_and_missing_input_have_distinct_exit_codes(tmp_path):
    missing = tmp_path / "missing.jsonl"
    assert _cli("validate-transcripts", missing, "--max-record-bytes", "0").returncode == 2
    assert _cli("validate-transcripts", missing).returncode == 3
