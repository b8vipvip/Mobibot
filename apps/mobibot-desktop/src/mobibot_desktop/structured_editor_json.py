"""Strict bounded JSON used by modal structured-step and condition editors."""

import json
import math


_MAX_EDITOR_JSON_BYTES = 16 * 1024 * 1024
_MAX_EDITOR_JSON_DEPTH = 64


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


def _validate_decoded_json(value, depth=0):
    if depth > _MAX_EDITOR_JSON_DEPTH:
        raise ValueError("JSON 参数编码无效或嵌套过深")
    if isinstance(value, str):
        # Escaped isolated UTF-16 surrogates can pass raw UTF-8 validation
        # and json.loads(), but cannot be persisted as strict UTF-8 later.
        value.encode("utf-8")
    elif isinstance(value, dict):
        for key, item in value.items():
            key.encode("utf-8")
            _validate_decoded_json(item, depth + 1)
    elif isinstance(value, list):
        for item in value:
            _validate_decoded_json(item, depth + 1)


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
        _validate_decoded_json(parsed)
    except (UnicodeError, RecursionError) as error:
        raise ValueError("JSON 参数编码无效或嵌套过深") from error
    if not isinstance(parsed, dict):
        raise ValueError("JSON 参数必须为对象")
    return parsed
