"""Decode bounded requests received by the local UI server."""

from __future__ import annotations

import json
from typing import Any

MAX_JSON_BYTES = 1_048_576
MAX_JSON_DEPTH = 64


def decode_json_body(body: bytes) -> Any:
    """Decode one bounded UTF-8 JSON body."""

    if len(body) > MAX_JSON_BYTES:
        raise ValueError("request body is too large")
    try:
        text = body.decode("utf-8")
    except UnicodeDecodeError as error:
        raise ValueError("request body must be UTF-8") from error
    _check_json_depth(text)
    try:
        return json.loads(
            text,
            parse_constant=lambda value: _reject_constant(value),
        )
    except json.JSONDecodeError as error:
        raise ValueError("request body must contain valid JSON") from error
    except RecursionError as error:
        raise ValueError("request JSON nesting is too deep") from error


def _check_json_depth(text: str) -> None:
    """Bound container nesting before calling the recursive JSON decoder."""

    depth = 0
    in_string = False
    escaped = False
    for character in text:
        if in_string:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
        elif character == '"':
            in_string = True
        elif character in "{[":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise ValueError(
                    f"request JSON nesting exceeds {MAX_JSON_DEPTH} levels"
                )
        elif character in "}]":
            depth -= 1


def _reject_constant(value: str) -> None:
    raise ValueError(f"nonfinite JSON number is not allowed: {value}")


__all__ = ["MAX_JSON_BYTES", "MAX_JSON_DEPTH", "decode_json_body"]
