"""V1 worker protocol uses unambiguous JSON and exact numeric encoding."""

import json
from typing import Any


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(_: str) -> None:
    raise ValueError("Non-finite JSON number")


def read_object(data: str | bytes) -> dict[str, Any]:
    result = json.loads(data, object_pairs_hook=_object, parse_constant=_reject_constant)
    if not isinstance(result, dict):
        raise ValueError("Expected JSON object")
    return result


def canonical_json(payload: dict[str, Any]) -> bytes:
    return json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")
