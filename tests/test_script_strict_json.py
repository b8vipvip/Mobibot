"""Script JSON must represent a unique reviewed action and finite values."""
import pytest
from mobibot import AutomationScript


@pytest.mark.parametrize("step", [
    '{"action":"wait","action":"tap","params":{"x":1,"y":2}}',
    '{"action":"tap","params":{"x":1,"x":100,"y":2}}',
    r'{"action":"tap","params":{"x":1,"\u0078":100,"y":2}}',
    '{"action":"wait","params":{"seconds":0},"params":{"seconds":1}}',
    '{"action":"set_variable","params":{"name":"data","value":{"x":1,"x":2}}}',
])
def test_script_rejects_duplicate_fields_before_execution(step: str) -> None:
    with pytest.raises(ValueError, match="重复字段"):
        AutomationScript.from_json('{"name":"demo","version":1,"steps":[' + step + ']}')

@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e9999"])
def test_script_rejects_nonfinite_numbers(value: str) -> None:
    with pytest.raises(ValueError, match="数字必须有限"):
        AutomationScript.from_json(
            '{"name":"demo","version":1,"steps":[{"action":"set_variable",'
            '"params":{"name":"data","value":' + value + '}}]}'
        )


def test_script_valid_round_trip_remains_unchanged() -> None:
    src = '{"name":"demo","version":1,"steps":[{"action":"wait","params":{"seconds":0.25}}]}'
    script = AutomationScript.from_json(src)
    assert AutomationScript.from_json(script.to_json()) == script


def test_oversized_step_list_and_invalid_envelope_fail_before_constructing_steps(monkeypatch):
    import json

    from mobibot import script as script_module

    step = {"action": "wait", "params": {"seconds": 0}}
    received = []

    def unexpected_step(*args, **kwargs):
        received.append((args, kwargs))
        raise AssertionError("must reject before building steps")

    monkeypatch.setattr(script_module, "ScriptStep", unexpected_step)
    for value in (
        {"version": 1, "name": "demo", "steps": [step] * 10_001},
        {"version": True, "name": "demo", "steps": [step]},
        {"version": 1, "name": "", "steps": [step]},
    ):
        with pytest.raises(ValueError):
            AutomationScript.from_json(json.dumps(value))
    assert received == []


def test_raw_script_bytes_budget_is_enforced_before_json_parser(monkeypatch):
    from mobibot import script as script_module

    def unexpected_parse(*args, **kwargs):
        raise AssertionError("oversized input must not enter JSON parser")

    monkeypatch.setattr(script_module, "_MAX_SCRIPT_JSON_BYTES", 64)
    monkeypatch.setattr(script_module.json, "loads", unexpected_parse)
    for payload in ("x" * 65, "字" * 22):
        with pytest.raises(ValueError, match="16 MiB"):
            AutomationScript.from_json(payload)
