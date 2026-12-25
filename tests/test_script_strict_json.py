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
