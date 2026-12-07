"""Materialize a frozen scenario request before issuing any HTTP."""

from __future__ import annotations

import json
import math
import re
from typing import Any
from urllib.parse import quote

PATH_PARAM = re.compile(r"\{([^{}]+)\}")
BAD_POINTER_ESCAPE = re.compile(r"~(?![01])")


class ScenarioInputError(ValueError):
    """An invalid binding stopped request construction."""


def scalar_type(value: Any) -> str:
    return {str: "string", int: "integer", float: "number", bool: "boolean"}.get(
        type(value), ""
    )


def parse_value(raw: str, value_type: str) -> Any:
    if not raw.strip():
        raise ValueError("empty value")
    if value_type == "string":
        return raw
    value = json.loads(raw)
    if value_type in {"array", "object"} and isinstance(
        value, list if value_type == "array" else dict
    ):
        json.dumps(value, allow_nan=False)
        return value
    if value_type == "number" and type(value) in {int, float} and math.isfinite(value):
        return value
    if value_type in {"integer", "boolean"} and scalar_type(value) == value_type:
        return value
    raise ValueError("invalid value type")


def scalar_text(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, allow_nan=False)


def read_pointer(response: dict[str, Any], pointer: str) -> Any:
    if not pointer.startswith("/") or BAD_POINTER_ESCAPE.search(pointer):
        raise ValueError("invalid response pointer")
    value = json.loads(response.get("body") or "null")
    for token in pointer[1:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif (
            isinstance(value, list)
            and re.fullmatch(r"0|[1-9][0-9]*", key)
            and len(key) <= len(str(len(value)))
            and int(key) < len(value)
        ):
            value = value[int(key)]
        else:
            raise ValueError("response field is missing")
    return value


def build_scenario_request(
    template: dict[str, Any], runtime_vars: dict[str, str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    step_id = template["scenarioStepId"]
    body_type = template["bodyType"]
    body: Any = {}
    path_values: dict[str, str] = {}
    headers: dict[str, str] = {}
    query: dict[str, str] = {}
    for binding in template["scenarioBindings"]:
        location, *path = binding["target"]
        try:
            value = parse_value(
                runtime_vars.get(binding["name"], ""), binding["valueType"]
            )
            if location == "body":
                if not path:
                    body = value
                else:
                    obj = body
                    for part in path[:-1]:
                        obj = obj.setdefault(part, {})
                    obj[path[-1]] = value if body_type == "json" else scalar_text(value)
            elif location == "path":
                text = scalar_text(value)
                if text in {".", ".."}:
                    raise ValueError("invalid path segment")
                path_values[path[0]] = quote(text, safe="")
            elif location == "query":
                query[path[0]] = scalar_text(value)
            elif location == "header":
                text = scalar_text(value)
                if "\r" in text or "\n" in text:
                    raise ValueError("invalid header")
                headers[path[0]] = text
        except (TypeError, ValueError, OverflowError) as exc:
            field = "/".join(binding["target"])
            raise ScenarioInputError(
                f"步骤 {step_id} 的 /{field} 缺少有效输入"
            ) from exc

    def replace_path(match: re.Match[str]) -> str:
        name = match.group(1)
        if name not in path_values:
            raise ScenarioInputError(f"步骤 {step_id} 的 /path/{name} 缺少有效输入")
        return path_values[name]

    path = PATH_PARAM.sub(replace_path, template["urlTemplate"])
    url = template["baseUrl"].rstrip("/") + path
    request = {
        "method": template["method"],
        "url": url,
        "headers": headers,
        "query": query,
        "timeoutMs": template["timeoutMs"],
    }
    if body_type == "json":
        request["json"] = body
    elif body_type == "form":
        request["data"] = body
    snapshot = {
        "method": template["method"],
        "url": url,
        "headersJson": json.dumps(headers),
        "queryJson": json.dumps(query),
        "bodyType": body_type,
        "body": json.dumps(body, ensure_ascii=False, allow_nan=False)
        if body_type != "none"
        else "",
    }
    return snapshot, request
