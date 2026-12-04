"""Mechanical alignment for the confirmed API request and assertions."""

import re
from collections import Counter
from copy import deepcopy
from typing import Any

from testing_agent.core.errors import ErrBadRequest, dynamic_error

SECTIONS = {"headers", "query", "path_params", "json", "data"}
REQUIRED = re.compile(r"(?<![非不])必传")
INVALID_POINTER = re.compile(r"~(?![01])")
RESPONSE_PATH = re.compile(r"\$(?:\.[A-Za-z0-9_-]+|\[[0-9]+\])*")
RESPONSE_TOKEN = re.compile(r"\.([A-Za-z0-9_-]+)|\[([0-9]+)\]")


def _reject(message: str) -> None:
    raise dynamic_error(ErrBadRequest, message)


def _pointer(path: Any) -> tuple[str, ...]:
    if not isinstance(path, str) or not path.startswith("/") or INVALID_POINTER.search(path):
        raise ErrBadRequest()
    return tuple(part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/"))


def _at(value: Any, tokens: tuple[str, ...]) -> tuple[bool, Any]:
    for part in tokens:
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif (
            isinstance(value, list)
            and part.isascii()
            and part.isdecimal()
            and int(part) < len(value)
        ):
            value = value[int(part)]
        else:
            return False, None
    return True, value


def _operations(case: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    patch = case.get("patch", {})
    if not isinstance(patch, dict) or set(patch) - SECTIONS:
        raise ErrBadRequest()
    for section, operations in patch.items():
        if not isinstance(operations, list):
            raise ErrBadRequest()
        seen: set[tuple[str, ...]] = set()
        for step in operations:
            if (
                not isinstance(step, dict)
                or step.get("op") not in ("add", "replace", "remove")
                or set(step)
                != ({"op", "path"} if step.get("op") == "remove" else {"op", "path", "value"})
            ):
                raise ErrBadRequest()
            tokens = _pointer(step["path"])
            if (section in {"headers", "query", "path_params"} and len(tokens) != 1) or any(
                tokens[: len(prior)] == prior or prior[: len(tokens)] == tokens for prior in seen
            ):
                raise ErrBadRequest()
            if section == "path_params" and step["op"] == "remove":
                raise ErrBadRequest()
            seen.add(tokens)
    return patch


def _patch(value: Any, operations: list[dict[str, Any]]) -> Any:
    patched = deepcopy(value)
    for step in operations:
        tokens = _pointer(step["path"])
        found, parent = _at(patched, tokens[:-1])
        name = tokens[-1]
        op = step["op"]
        if not found:
            raise ErrBadRequest()
        if isinstance(parent, dict):
            if name not in parent:
                raise ErrBadRequest()
            if op == "remove":
                del parent[name]
            else:
                parent[name] = step["value"]
        elif isinstance(parent, list):
            if name == "-" and op == "add":
                parent.append(step["value"])
                continue
            if not name.isascii() or not name.isdecimal():
                raise ErrBadRequest()
            index = int(name)
            if index > len(parent) or (index == len(parent) and op != "add"):
                raise ErrBadRequest()
            if op == "add":
                parent.insert(index, step["value"])
            elif op == "replace":
                parent[index] = step["value"]
            else:
                del parent[index]
        else:
            raise ErrBadRequest()
    return patched


def _assertion(item: Any) -> tuple[str, str, str, str]:
    keys = ("assertSource", "targetExpr", "comparator", "expectedValue")
    if not isinstance(item, dict) or any(not isinstance(item.get(key, ""), str) for key in keys):
        raise ErrBadRequest()
    return (
        item.get("assertSource", ""),
        item.get("targetExpr", ""),
        item.get("comparator", ""),
        item.get("expectedValue", ""),
    )


def _expected_assertions(case: dict[str, Any]) -> Counter[tuple[str, str, str, str]]:
    expected = case["expected"]
    status = expected.get("statusClass")
    business = expected.get("assertions", [])
    if status not in ("2xx", "4xx") or not isinstance(business, list):
        raise ErrBadRequest()
    assertions = Counter(_assertion(item) for item in business)
    if any(item[0] not in {"header", "body_jsonpath", "body_text"} for item in assertions):
        raise ErrBadRequest()
    low = "200" if status == "2xx" else "400"
    high = "300" if status == "2xx" else "500"
    assertions.update([("status_code", "", "gte", low), ("status_code", "", "lt", high)])
    return assertions


def validate_design_request(
    case: dict[str, Any], endpoint: dict[str, Any], extraction: dict[str, Any]
) -> None:
    if any(endpoint.get(key) != extraction.get(key) for key in ("method", "path")):
        raise ErrBadRequest()
    for section, operations in _operations(case).items():
        if section not in extraction:
            raise ErrBadRequest()
        _patch(extraction[section], operations)
    for source, target, _, _ in _expected_assertions(case):
        if source == "body_jsonpath":
            if not RESPONSE_PATH.fullmatch(target):
                raise ErrBadRequest()
            tokens = tuple(key or index for key, index in RESPONSE_TOKEN.findall(target))
            if "response" not in extraction or not _at(extraction["response"], tokens)[0]:
                _reject("设计断言字段不在冻结提取的响应中")


def _same_value(actual: Any, expected: Any) -> bool:
    if isinstance(actual, dict) and isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(
            _same_value(value, expected[key]) for key, value in actual.items()
        )
    if isinstance(actual, list) and isinstance(expected, list):
        return len(actual) == len(expected) and all(
            _same_value(left, right) for left, right in zip(actual, expected, strict=True)
        )
    if type(actual) in {int, float} and type(expected) in {int, float}:
        return actual == expected
    return type(actual) is type(expected) and actual == expected


def _check_section(
    actual: Any,
    base: Any,
    operations: list[dict[str, Any]],
    required: set[str],
    *,
    headers: bool = False,
) -> None:
    patched = _patch(base, operations)
    normalize = str.lower if headers else str
    if isinstance(patched, dict):
        if not isinstance(actual, dict) or any(not isinstance(key, str) for key in actual):
            _reject("YAML 请求字段必须是对象")
        compare_keys = {normalize(key) for key in patched}
        actual_keys = {normalize(key) for key in actual}
        specified = {
            normalize(tokens[0])
            for step in operations
            if step["op"] != "remove" and len(tokens := _pointer(step["path"])) == 1
        }
        if (
            len(actual_keys) != len(actual)
            or not actual_keys <= compare_keys
            or not (({normalize(key) for key in required} & compare_keys) | specified)
            <= actual_keys
        ):
            _reject("YAML 请求字段与冻结提取及设计补丁不一致")
    elif isinstance(patched, list) and (
        not isinstance(actual, list) or len(actual) != len(patched)
    ):
        _reject("YAML 请求数组与设计补丁不一致")
    if headers and isinstance(actual, dict):
        actual = {key.lower(): value for key, value in actual.items()}
    for step in operations:
        tokens = _pointer(step["path"])
        if headers:
            tokens = (tokens[0].lower(), *tokens[1:])
        found, value = _at(actual, tokens)
        # Array removals shift the indices. Verify length at the affected array.
        _, parent = _at(patched, _pointer(step["path"])[:-1])
        if isinstance(parent, list):
            exists, actual_parent = _at(actual, tokens[:-1])
            if (
                not exists
                or not isinstance(actual_parent, list)
                or len(actual_parent) != len(parent)
            ):
                _reject("YAML 请求数组与设计补丁不一致")
            if tokens[-1] == "-":
                found, value = bool(actual_parent), actual_parent[-1] if actual_parent else None
            if step["op"] == "remove":
                continue
        if step["op"] == "remove":
            if found:
                _reject("YAML 缺少设计要求的字段删除")
        elif not found or not (
            str(value) == str(step["value"]) if headers else _same_value(value, step["value"])
        ):
            _reject("YAML 缺少设计要求的补丁值")


def validate_case_request(
    row: dict[str, Any],
    case: dict[str, Any],
    endpoint: dict[str, Any],
    extraction: dict[str, Any],
    definition: dict[str, Any],
) -> None:
    validate_design_request(case, endpoint, extraction)
    operations = _operations(case)
    path = extraction["path"]
    for step in operations.get("path_params", []):
        (token,) = _pointer(step["path"])
        path = path.replace("{" + token + "}", str(step["value"]))
    if row.get("urlTemplate") != path:
        _reject("YAML 的 URL 与设计路径补丁不一致")
    for name in ("headers", "query", "json", "data"):
        if name in {"json", "data"} and name not in extraction:
            continue
        baseline = extraction.get(name, {})
        actual = row.get(name, {}) if name in {"headers", "query"} else row.get("bodyJson")
        if name == "data" and definition["bodyType"] == "raw":
            actual = row.get("bodyText")
            if not isinstance(baseline, str) or actual != baseline:
                _reject("YAML 原始请求体与冻结提取不一致")
            continue
        required = (
            {
                key
                for key, value in baseline.items()
                if isinstance(value, str) and REQUIRED.search(value)
            }
            if isinstance(baseline, dict)
            else set()
        )
        if name in {"headers", "query"}:
            required.update(item["name"] for item in definition[name] if item.get("required"))
        else:
            schema = definition.get("bodySchema")
            if isinstance(schema, dict):
                required.update(schema.get("required", []))
        _check_section(
            actual, baseline, operations.get(name, []), required, headers=name == "headers"
        )
    body_type = definition["bodyType"]
    if (
        row.get("bodyType", "json") != body_type
        or (body_type in {"none", "raw"} and row.get("bodyJson") is not None)
        or (body_type != "raw" and row.get("bodyText"))
    ):
        _reject("YAML 请求体类型与冻结接口不一致")
    assertions = row.get("assertRules", [])
    if (
        row.get("enabled", True) is not True
        or not isinstance(assertions, list)
        or any(
            not isinstance(rule, dict) or rule.get("enabled", True) is not True
            for rule in assertions
        )
        or Counter(_assertion(rule) for rule in assertions) != _expected_assertions(case)
    ):
        _reject("YAML 的状态或业务断言与冻结设计不一致")
