"""Validate request structure for confirmed API matches."""

from dataclasses import dataclass, field
from typing import Any

from testing_agent_ai_worker.tasks.api_case_generate.contracts import ApiCase
from testing_agent_ai_worker.tasks.api_case_generate.design_contract import pointer_tokens
from testing_agent_ai_worker.tasks.api_case_generate.request_schema import (
    object_schema,
    property_schema,
    request_schemas,
    required_keys,
    validate_extracted_structure,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError


@dataclass
class _RequestNode:
    value: Any
    literal: bool = False
    touched: bool = False
    removed: set[str] = field(default_factory=set)

    @classmethod
    def from_value(cls, value: Any, *, literal: bool = False) -> "_RequestNode":
        if isinstance(value, dict):
            value = {key: cls.from_value(item, literal=literal) for key, item in value.items()}
        elif isinstance(value, list):
            value = [cls.from_value(item, literal=literal) for item in value]
        return cls(value, literal=literal)


def _array_index(token: str, bound: int) -> int:
    digits = token.lstrip("0") or "0"
    if not token or not token.isascii() or not token.isdecimal() or len(digits) > len(str(bound)):
        raise ModelContractError("设计补丁数组索引无效")
    return int(digits)


def _apply(value: Any, operations: list[dict], *, parameter: bool = False) -> _RequestNode:
    """Apply design operations in order while keeping requirements on the moved array items."""
    root = _RequestNode.from_value(value)
    for step in operations:
        tokens = pointer_tokens(step["path"])
        if parameter and len(tokens) != 1:
            raise ModelContractError("确认来源的参数区补丁只允许顶层字段")
        op = step["op"]
        if op not in {"add", "replace", "remove"}:
            raise ModelContractError("确认来源的设计补丁操作无效")
        target = root
        target.touched = True
        for token in tokens[:-1]:
            parent = target.value
            try:
                if isinstance(parent, dict):
                    target = parent[token]
                elif isinstance(parent, list):
                    target = parent[_array_index(token, len(parent))]
                else:
                    raise ModelContractError("设计补丁父值必须为对象或数组")
            except (KeyError, IndexError):
                raise ModelContractError("设计补丁父路径不存在") from None
            target.touched = True
        parent = target.value
        key = tokens[-1]
        if isinstance(parent, dict):
            if key not in parent and not (op == "add" and key in target.removed):
                raise ModelContractError("设计补丁目标字段不存在")
            if op == "remove":
                del parent[key]
                target.removed.add(key)
            else:
                parent[key] = _RequestNode.from_value(step["value"], literal=True)
                target.removed.discard(key)
        elif isinstance(parent, list):
            index = len(parent) if key == "-" and op == "add" else _array_index(key, len(parent))
            if index > len(parent) or (index == len(parent) and op != "add"):
                raise ModelContractError("设计补丁数组索引越界")
            if op == "remove":
                parent.pop(index)
            elif op == "add":
                parent.insert(index, _RequestNode.from_value(step["value"], literal=True))
            else:
                parent[index] = _RequestNode.from_value(step["value"], literal=True)
        else:
            raise ModelContractError("设计补丁目标必须为对象或数组")
    return root


def _check_value(
    actual: Any, expected: _RequestNode, definition: Any, *, negative: bool, headers: bool = False
) -> None:
    schema = object_schema(definition)
    value = expected.value
    if isinstance(value, dict):
        if not isinstance(actual, dict) or any(not isinstance(key, str) for key in actual):
            raise ModelContractError("YAML 请求字段必须是对象")
        normalize = str.lower if headers else str
        required = required_keys(schema, headers=headers)
        fields = {normalize(key): item for key, item in actual.items()}
        if negative:
            removed = {normalize(key) for key in expected.removed}
            if headers and removed & fields.keys():
                raise ModelContractError("YAML 仍包含设计要求删除的同名请求头")
            required -= removed
        keys = {normalize(key): item for key, item in value.items()}
        required.update(
            key for key, item in keys.items() if expected.literal or item.literal or item.touched
        )
        if not required <= fields.keys():
            raise ModelContractError("YAML 请求缺少必传字段或设计补丁字段")
        if (
            not fields.keys() <= keys.keys()
            or len(fields) != len(actual)
            or (
                schema.get("additionalProperties") is False
                and not actual.keys() <= object_schema(schema.get("properties")).keys()
            )
        ):
            raise ModelContractError("YAML 请求包含冻结提取及补丁之外的字段")
        for key, item in fields.items():
            _check_value(
                item, keys[key], property_schema(schema, key), negative=negative, headers=headers
            )
    elif isinstance(value, list):
        if not isinstance(actual, list) or len(actual) != len(value):
            raise ModelContractError("YAML 请求数组长度或结构与设计补丁不一致")
        for item, expected_item in zip(actual, value, strict=True):
            _check_value(item, expected_item, schema.get("items"), negative=negative)
    elif expected.literal:
        same = (
            str(actual) == str(value)
            if headers
            else actual == value
            if type(actual) in {int, float} and type(value) in {int, float}
            else type(actual) is type(value) and actual == value
        )
        if not same:
            raise ModelContractError("YAML 请求未落实设计补丁的最终值")
    elif isinstance(actual, (dict, list)):
        raise ModelContractError("YAML 请求字段结构与冻结提取不一致")
    else:
        validate_extracted_structure(actual, schema)


def validate_matched_request(
    case: ApiCase, extraction: dict, design: dict, definition: dict
) -> None:
    """Compare a confirmed single request against the patched, frozen request structure."""
    patch = design.get("patch", {})
    status = design["expected"]["statusClass"]
    path_ops = patch.get("path_params", [])
    if any(step["op"] == "remove" for step in path_ops):
        raise ModelContractError("路径参数不能删除")
    path = extraction["path"]
    for key, node in _apply(
        extraction.get("path_params", {}), path_ops, parameter=True
    ).value.items():
        if node.literal:
            path = path.replace("{" + key + "}", str(node.value))
    if case.urlTemplate != path:
        raise ModelContractError("YAML 的 URL 与设计路径补丁不一致")

    schemas = request_schemas(definition)
    for name in ("headers", "query"):
        expected = _apply(extraction.get(name, {}), patch.get(name, []), parameter=True)
        _check_value(
            getattr(case, name),
            expected,
            schemas[name],
            negative=status == "4xx",
            headers=name == "headers",
        )

    body_type = definition["bodyType"]
    if case.bodyType != body_type or (body_type != "raw" and case.bodyText):
        raise ModelContractError("YAML 请求体类型或正文与冻结接口不一致")
    section = {"json": "json", "form": "data"}.get(body_type)
    if ({"json", "data"} - {section}) & patch.keys():
        raise ModelContractError("设计补丁与冻结请求体类型不一致")
    if body_type == "raw":
        if case.bodyText != extraction.get("data") or case.bodyText != definition["bodyText"]:
            raise ModelContractError("YAML 原始请求体与冻结提取不一致")
    elif section is not None:
        expected = _apply(extraction[section], patch.get(section, []))
        _check_value(case.bodyJson, expected, schemas[section], negative=status == "4xx")
