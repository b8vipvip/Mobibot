import pytest

from mobibot_desktop.structured_editor_json import parse_editor_object


@pytest.mark.parametrize("raw", [
    '{"x":1,"x":2}',
    r'{"x":1,"\u0078":2}',
    '{"value":{"a":1,"a":2}}',
    '{"x":NaN}',
    '{"x":1e9999}',
    '{"value":-Infinity}',
    '[]',
])
def test_editor_object_rejects_ambiguous_or_nonfinite_input(raw):
    with pytest.raises(ValueError):
        parse_editor_object(raw)


def test_editor_object_preserves_valid_nested_data():
    assert parse_editor_object('{"value":{"count":1.5,"name":"中文"}}') == {
        "value": {"count": 1.5, "name": "中文"},
    }
