from copy import deepcopy

import pytest
import yaml
from pydantic import ValidationError

from voice_safety.policies.config import PolicyConfigError, load_policy
from voice_safety.policies.registry import REGISTRY
from voice_safety.schemas import Severity


def test_load_valid_config_and_registry(policy):
    assert policy.schema_version == 1
    assert policy.policy_version == "1.0.0"
    assert len(policy.rules) == 8
    assert {rule.evaluator for rule in policy.rules} == REGISTRY.keys()
    assert policy.rules[0].severity is Severity.HIGH
    assert policy.rules[0].parameters.phrases[0] == ("i", "guarantee")
    with pytest.raises(ValidationError):
        policy.rules[0].enabled = False


@pytest.mark.parametrize(
    "change",
    [
        lambda p: p.pop("policy_version"),
        lambda p: p.update(schema_version=2),
        lambda p: p.update(policy_version="unknown"),
        lambda p: p.update(unexpected=True),
        lambda p: p["rules"].append(deepcopy(p["rules"][0])),
        lambda p: p["rules"][0].update(evaluator="not_registered"),
        lambda p: p["rules"][0].update(severity="urgent"),
        lambda p: p["rules"][0]["parameters"].update(phrases=["RIGHT NOW", "right-now"]),
        lambda p: p["rules"][5].update(
            evaluator="event_presence", parameters={"required_event": "identity_verified"}
        ),
    ],
)
def test_invalid_policy_is_rejected(policy_path, tmp_path, change):
    data = yaml.safe_load(policy_path.read_text(encoding="utf-8"))
    change(data)
    path = tmp_path / "bad.yaml"
    path.write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    with pytest.raises(PolicyConfigError, match="^invalid_policy_config$"):
        load_policy(path)


@pytest.mark.parametrize(
    "body",
    [
        b"rules: [{parameters: {phrases: [value], phrases: [private]}}]\n",
        b"a: &alias 1\nb: *alias",
        b"schema_version: !!int ''",
        b"!!map [private]",
        b"!!python/name:builtins.print",
    ],
)
def test_reject_unsafe_or_invalid_yaml_with_sanitized_error(tmp_path, body):
    path = tmp_path / "bad.yaml"
    path.write_bytes(body)
    with pytest.raises(PolicyConfigError, match="^invalid_policy_yaml$"):
        load_policy(path)
