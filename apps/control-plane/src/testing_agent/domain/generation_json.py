"""Strict JSON decoding shared by artifact validation and fingerprinting."""

import json
import math


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _finite_number(token: str) -> float:
    number = float(token)
    if not math.isfinite(number):
        raise ValueError("non-finite JSON number")
    return number


def parse_generation_json(content: str) -> object:
    try:
        return json.loads(
            content,
            object_pairs_hook=_unique_object,
            parse_float=_finite_number,
            parse_constant=_finite_number,
        )
    except RecursionError as exc:
        raise ValueError("JSON nesting too deep") from exc
