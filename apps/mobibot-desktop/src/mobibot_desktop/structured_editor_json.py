"""Strict bounded JSON used by modal structured-step and condition editors."""

import json
import math


_MAX_EDITOR_JSON_BYTES = 16 * 1024 * 1024


def _unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON 参数包含重复字段")
        result[key] = value
    return result


def _finite_number(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON 参数数字必须有限")
    return number


def parse_editor_object(raw: str) -> dict:
    if not isinstance(raw, str):
        raise TypeError("JSON 参数必须为文本")
    if len(raw) > _MAX_EDITOR_JSON_BYTES:
        raise ValueError("JSON 参数超过 16 MiB 限制")
    try:
        if len(raw.encode("utf-8")) > _MAX_EDITOR_JSON_BYTES:
            raise ValueError("JSON 参数超过 16 MiB 限制")
        parsed = json.loads(
            raw, object_pairs_hook=_unique_fields, parse_float=_finite_number,
            parse_constant=_finite_number,
        )
    except (UnicodeError, RecursionError) as error:
        raise ValueError("JSON 参数编码无效或嵌套过深") from error
    if not isinstance(parsed, dict):
        raise ValueError("JSON 参数必须为对象")
    return parsed
