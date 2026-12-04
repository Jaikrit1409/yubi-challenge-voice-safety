import string

import pytest
from hypothesis import given, settings, strategies as st

from voice_safety.cli import main


def test_smoke(capsys):
    assert main(["smoke"]) == 0
    assert capsys.readouterr().out == "voice-safety smoke: OK\n"


def test_command_is_required(capsys):
    with pytest.raises(SystemExit, match="^2$"):
        main([])
    assert "required" in capsys.readouterr().err


@settings(derandomize=True)
@given(st.text(alphabet=string.ascii_lowercase, min_size=1).filter(lambda name: name != "smoke"))
def test_unknown_commands_are_rejected(command):
    with pytest.raises(SystemExit, match="^2$"):
        main([command])
