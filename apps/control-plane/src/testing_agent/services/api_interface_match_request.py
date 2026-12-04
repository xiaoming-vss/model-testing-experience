"""Mechanical alignment for the confirmed API request and assertions."""

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, NoReturn

from testing_agent.core.errors import ErrBadRequest, dynamic_error

SECTIONS = {"headers", "query", "path_params", "json", "data"}
INVALID_POINTER = re.compile(r"~(?![01])")
RESPONSE_PATH = re.compile(r"\$(?:\.[A-Za-z0-9_-]+|\[[0-9]+\])*")
RESPONSE_TOKEN = re.compile(r"\.([A-Za-z0-9_-]+)|\[([0-9]+)\]")


def _reject(message: str) -> NoReturn:
    raise dynamic_error(ErrBadRequest, message)


def _pointer(path: Any) -> tuple[str, ...]:
    if not isinstance(path, str) or not path.startswith("/") or INVALID_POINTER.search(path):
        raise ErrBadRequest()
    return tuple(part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/"))


def _array_index(token: str, length: int) -> int | None:
    index = token.lstrip("0") or "0"
    if not token or not index.isascii() or not index.isdecimal() or len(index) > len(str(length)):
        return None
    return int(index)


def _at(value: Any, tokens: tuple[str, ...]) -> tuple[bool, Any]:
    for part in tokens:
        if isinstance(value, dict) and part in value:
            value = value[part]
        elif isinstance(value, list):
            index = _array_index(part, len(value))
            if index is None or index >= len(value):
                return False, None
            value = value[index]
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
        for step in operations:
            if (
                not isinstance(step, dict)
                or step.get("op") not in ("add", "replace", "remove")
                or set(step)
                != ({"op", "path"} if step.get("op") == "remove" else {"op", "path", "value"})
            ):
                raise ErrBadRequest()
            tokens = _pointer(step["path"])
            if section in {"headers", "query", "path_params"} and len(tokens) != 1:
                raise ErrBadRequest()
            if section == "path_params" and step["op"] == "remove":
                raise ErrBadRequest()
    return patch


@dataclass
class RequestValue:
    value: Any
    literal: bool = False
    removed: set[str] = field(default_factory=set)
    patched: bool = False

    def materialize(self) -> Any:
        if isinstance(self.value, dict):
            return {key: node.materialize() for key, node in self.value.items()}
        if isinstance(self.value, list):
            return [node.materialize() for node in self.value]
        return self.value


def _request_value(value: Any, *, literal: bool = False) -> RequestValue:
    if isinstance(value, dict):
        return RequestValue(
            {key: _request_value(item, literal=literal) for key, item in value.items()},
            literal,
        )
    if isinstance(value, list):
        return RequestValue([_request_value(item, literal=literal) for item in value], literal)
    return RequestValue(value, literal)


def _patch(value: Any, operations: list[dict[str, Any]]) -> RequestValue:
    patched = _request_value(value)
    for step in operations:
        tokens = _pointer(step["path"])
        target = patched
        parents = [target]
        for token in tokens[:-1]:
            found, target = _at(target.value, (token,))
            if not found:
                raise ErrBadRequest()
            parents.append(target)
        parent = target.value
        name = tokens[-1]
        op = step["op"]
        for container in parents:
            container.patched = True
        if isinstance(parent, dict):
            if name not in parent and not (op == "add" and name in target.removed):
                raise ErrBadRequest()
            if op == "remove":
                del parent[name]
                target.removed.add(name)
            else:
                parent[name] = _request_value(step["value"], literal=True)
                target.removed.discard(name)
        elif isinstance(parent, list):
            if name == "-" and op == "add":
                parent.append(_request_value(step["value"], literal=True))
                continue
            index = _array_index(name, len(parent))
            if index is None or index > len(parent) or (index == len(parent) and op != "add"):
                raise ErrBadRequest()
            if op == "add":
                parent.insert(index, _request_value(step["value"], literal=True))
            elif op == "replace":
                parent[index] = _request_value(step["value"], literal=True)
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
    case: dict[str, Any],
    endpoint: dict[str, Any],
    extraction: dict[str, Any],
    definition: dict[str, Any],
) -> None:
    if any(endpoint.get(key) != extraction.get(key) for key in ("method", "path")):
        raise ErrBadRequest()
    for section, operations in _operations(case).items():
        if section not in extraction:
            raise ErrBadRequest()
        expected = _patch(extraction[section], operations)
        _check_value(
            expected.materialize(),
            expected,
            _request_schema(section, definition),
            negative=case["expected"]["statusClass"] == "4xx",
            headers=section == "headers",
        )
    for source, target, _, _ in _expected_assertions(case):
        if source == "body_jsonpath":
            if not RESPONSE_PATH.fullmatch(target):
                raise ErrBadRequest()
            tokens = tuple(key or index for key, index in RESPONSE_TOKEN.findall(target))
            if "response" not in extraction or not _at(extraction["response"], tokens)[0]:
                _reject("设计断言字段不在冻结提取的响应中")


def _schema_required(schema: dict[str, Any]) -> set[str]:
    required = schema.get("required")
    return (
        {key for key in required if isinstance(key, str)} if isinstance(required, list) else set()
    )


def _schema_container(schema: dict[str, Any]) -> type[dict] | type[list] | None:
    if schema.get("type") == "object" or "properties" in schema or _schema_required(schema):
        return dict
    if schema.get("type") == "array" or "items" in schema:
        return list
    return None


def _schema_properties(schema: dict[str, Any]) -> dict[str, Any]:
    properties = schema.get("properties")
    return properties if isinstance(properties, dict) else {}


def _request_schema(section: str, definition: dict[str, Any]) -> Any:
    if section in {"headers", "query", "path_params"}:
        field = "pathParams" if section == "path_params" else section
        return {
            "required": [
                parameter["name"]
                for parameter in definition[field]
                if parameter.get("required") or section == "path_params"
            ]
        }
    return definition.get("bodySchema")


def validate_extracted_structure(value: Any, definition: Any) -> None:
    """Check frozen containers recursively while allowing primitive extraction descriptors."""
    schema = definition if isinstance(definition, dict) else {}
    container = _schema_container(schema)
    if container and not isinstance(value, container):
        _reject("提取结果的对象或数组结构与冻结定义不一致")
    if isinstance(value, dict):
        properties = _schema_properties(schema)
        additional = schema.get("additionalProperties")
        if not _schema_required(schema) <= value.keys() or (
            additional is False and not value.keys() <= properties.keys()
        ):
            _reject("提取结果的字段与冻结定义不一致")
        for key, item in value.items():
            validate_extracted_structure(item, properties.get(key, additional))
    elif isinstance(value, list):
        for item in value:
            validate_extracted_structure(item, schema.get("items"))


def _check_value(
    actual: Any,
    expected: RequestValue,
    schema: Any,
    *,
    negative: bool,
    headers: bool = False,
) -> None:
    schema = schema if isinstance(schema, dict) else {}
    value = expected.value
    container = _schema_container(schema)
    if container and not isinstance(actual, container):
        if not (negative and expected.literal):
            _reject("YAML 请求的对象或数组结构与冻结定义不一致")
        # Only the exact replacement in a negative case can override a frozen type.
        schema = {}
    if isinstance(value, dict):
        if not isinstance(actual, dict) or any(not isinstance(key, str) for key in actual):
            _reject("YAML 请求字段必须是对象")
        properties = _schema_properties(schema)
        required = _schema_required(schema)
        normalize = str.lower if headers else str
        keys = {normalize(key): item for key, item in value.items()}
        required = {normalize(key) for key in required}
        if negative:
            required -= {normalize(key) for key in expected.removed}
        required.update(
            key for key, item in keys.items() if expected.literal or item.literal or item.patched
        )
        actual_fields = {normalize(key): item for key, item in actual.items()}
        if (
            len(actual_fields) != len(actual)
            or not required <= actual_fields.keys()
            or not actual_fields.keys() <= keys.keys()
            or (
                schema.get("additionalProperties") is False
                and not actual.keys() <= properties.keys()
            )
        ):
            _reject("YAML 请求字段与冻结提取及设计补丁不一致")
        for key, item in actual_fields.items():
            _check_value(
                item,
                keys[key],
                properties.get(key, schema.get("additionalProperties")),
                negative=negative,
                headers=headers,
            )
    elif isinstance(value, list):
        if not isinstance(actual, list) or len(actual) != len(value):
            _reject("YAML 请求数组与设计补丁不一致")
        for item, expected_item in zip(actual, value, strict=True):
            _check_value(item, expected_item, schema.get("items"), negative=negative)
    elif expected.literal:
        if headers:
            matches = str(actual) == str(value)
        elif type(actual) in {int, float} and type(value) in {int, float}:
            matches = actual == value
        else:
            matches = type(actual) is type(value) and actual == value
        if not matches:
            _reject("YAML 缺少设计要求的补丁值")
    elif isinstance(actual, (dict, list)):
        _reject("YAML 请求字段结构与冻结提取不一致")


def validate_case_request(
    row: dict[str, Any],
    case: dict[str, Any],
    endpoint: dict[str, Any],
    extraction: dict[str, Any],
    definition: dict[str, Any],
) -> None:
    validate_design_request(case, endpoint, extraction, definition)
    operations = _operations(case)
    path = extraction["path"]
    path_parameters = _patch(extraction.get("path_params", {}), operations.get("path_params", []))
    for token, parameter in path_parameters.value.items():
        if parameter.literal:
            path = path.replace("{" + token + "}", str(parameter.value))
    if row.get("urlTemplate") != path:
        _reject("YAML 的 URL 与设计路径补丁不一致")
    for name in ("headers", "query", "json", "data"):
        if name in {"json", "data"} and name not in extraction:
            continue
        baseline = extraction.get(name, {})
        actual = row.get(name, {}) if name in {"headers", "query"} else row.get("bodyJson")
        if name == "data" and definition["bodyType"] == "raw":
            actual = row.get("bodyText")
            if (
                not isinstance(baseline, str)
                or actual != baseline
                or actual != definition["bodyText"]
            ):
                _reject("YAML 原始请求体与冻结提取不一致")
            continue
        expected = _patch(baseline, operations.get(name, []))
        _check_value(
            actual,
            expected,
            _request_schema(name, definition),
            negative=case["expected"]["statusClass"] == "4xx",
            headers=name == "headers",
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
