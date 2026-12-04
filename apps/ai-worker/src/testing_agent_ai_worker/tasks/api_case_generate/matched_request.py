"""Validate request structure for confirmed API matches."""

from dataclasses import dataclass, field
from typing import Any

from testing_agent_ai_worker.tasks.api_case_generate.contracts import REQUIRED_MARKER, ApiCase
from testing_agent_ai_worker.tasks.api_case_generate.design_contract import pointer_tokens


def _schema(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _required(schema: dict) -> set[str]:
    fields = schema.get("required")
    return {key for key in fields if isinstance(key, str)} if isinstance(fields, list) else set()


def _property(schema: dict, key: str) -> Any:
    return _schema(schema.get("properties")).get(key, schema.get("additionalProperties"))


def request_structure(definition: Any) -> Any:
    """Project the request schema fields used by structural validation into the prompt."""
    if not isinstance(definition, dict):
        return definition if isinstance(definition, bool) else None
    shape = {key: definition[key] for key in ("type", "required") if key in definition}
    if isinstance(definition.get("properties"), dict):
        shape["properties"] = {
            key: request_structure(value) for key, value in definition["properties"].items()
        }
    for key in ("items", "additionalProperties"):
        if key in definition:
            shape[key] = request_structure(definition[key])
    return shape


def validate_extracted_structure(value: Any, definition: Any) -> None:
    """Check schema containers and required descendants without treating descriptors as values."""
    schema = _schema(definition)
    if schema.get("type") == "object" or "properties" in schema or _required(schema):
        if not isinstance(value, dict) or not _required(schema) <= value.keys():
            raise ValueError("提取结果遗漏冻结的请求体或响应字段")
    if schema.get("type") == "array" or "items" in schema:
        if not isinstance(value, list):
            raise ValueError("提取结果的冻结数组结构不完整")
    if isinstance(value, dict):
        if (
            schema.get("additionalProperties") is False
            and not value.keys() <= _schema(schema.get("properties")).keys()
        ):
            raise ValueError("提取结果包含冻结定义之外的字段")
        for key, item in value.items():
            validate_extracted_structure(item, _property(schema, key))
    elif isinstance(value, list):
        for item in value:
            validate_extracted_structure(item, schema.get("items"))


@dataclass
class _RequestNode:
    value: Any
    literal: bool = False
    touched: bool = False
    required: set[str] = field(default_factory=set)
    removed: set[str] = field(default_factory=set)

    @classmethod
    def from_value(
        cls, value: Any, *, literal: bool = False, previous: "_RequestNode | None" = None
    ) -> "_RequestNode":
        if isinstance(value, dict):
            object_replacement = previous is not None and isinstance(previous.value, dict)
            prior = previous.value if object_replacement else {}
            required = (
                previous.required.copy()
                if object_replacement
                else {
                    key
                    for key, item in value.items()
                    if not literal and isinstance(item, str) and REQUIRED_MARKER.search(item)
                }
            )
            return cls(
                {
                    key: cls.from_value(item, literal=literal, previous=prior.get(key))
                    for key, item in value.items()
                },
                literal=literal,
                required=required,
            )
        if isinstance(value, list):
            return cls([cls.from_value(item, literal=literal) for item in value], literal=literal)
        return cls(value, literal=literal)


def _array_index(token: str, bound: int) -> int:
    digits = token.lstrip("0") or "0"
    if not token or not token.isascii() or not token.isdecimal() or len(digits) > len(str(bound)):
        raise ValueError("设计补丁数组索引无效")
    return int(digits)


def _apply(value: Any, operations: list[dict], *, parameter: bool = False) -> _RequestNode:
    """Apply design operations in order while keeping requirements on the moved array items."""
    root = _RequestNode.from_value(value)
    for step in operations:
        tokens = pointer_tokens(step["path"])
        if parameter and len(tokens) != 1:
            raise ValueError("确认来源的参数区补丁只允许顶层字段")
        op = step["op"]
        if op not in {"add", "replace", "remove"}:
            raise ValueError("确认来源的设计补丁操作无效")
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
                    raise ValueError("设计补丁父值必须为对象或数组")
            except (KeyError, IndexError):
                raise ValueError("设计补丁父路径不存在") from None
            target.touched = True
        parent = target.value
        key = tokens[-1]
        if isinstance(parent, dict):
            if key not in parent and not (op == "add" and key in target.removed):
                raise ValueError("设计补丁目标字段不存在")
            if op == "remove":
                del parent[key]
                target.removed.add(key)
            else:
                parent[key] = _RequestNode.from_value(
                    step["value"], literal=True, previous=parent.get(key)
                )
                target.removed.discard(key)
        elif isinstance(parent, list):
            index = len(parent) if key == "-" and op == "add" else _array_index(key, len(parent))
            if index > len(parent) or (index == len(parent) and op != "add"):
                raise ValueError("设计补丁数组索引越界")
            if op == "remove":
                parent.pop(index)
            elif op == "add":
                parent.insert(index, _RequestNode.from_value(step["value"], literal=True))
            else:
                parent[index] = _RequestNode.from_value(
                    step["value"], literal=True, previous=parent[index]
                )
        else:
            raise ValueError("设计补丁目标必须为对象或数组")
    return root


def _check_value(
    actual: Any, expected: _RequestNode, definition: Any, *, negative: bool, headers: bool = False
) -> None:
    schema = _schema(definition)
    value = expected.value
    if isinstance(value, dict):
        if not isinstance(actual, dict) or any(not isinstance(key, str) for key in actual):
            raise ValueError("YAML 请求字段必须是对象")
        normalize = str.lower if headers else str
        required = {normalize(key) for key in expected.required | _required(schema)}
        if negative:
            required -= {normalize(key) for key in expected.removed}
        keys = {normalize(key): item for key, item in value.items()}
        fields = {normalize(key): item for key, item in actual.items()}
        required.update(
            key for key, item in keys.items() if expected.literal or item.literal or item.touched
        )
        if not required <= fields.keys():
            raise ValueError("YAML 请求缺少必传字段或设计补丁字段")
        if (
            not fields.keys() <= keys.keys()
            or len(fields) != len(actual)
            or (
                schema.get("additionalProperties") is False
                and not actual.keys() <= _schema(schema.get("properties")).keys()
            )
        ):
            raise ValueError("YAML 请求包含冻结提取及补丁之外的字段")
        for key, item in fields.items():
            _check_value(
                item, keys[key], _property(schema, key), negative=negative, headers=headers
            )
    elif isinstance(value, list):
        if not isinstance(actual, list) or len(actual) != len(value):
            raise ValueError("YAML 请求数组长度或结构与设计补丁不一致")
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
            raise ValueError("YAML 请求未落实设计补丁的最终值")
    elif isinstance(actual, (dict, list)):
        raise ValueError("YAML 请求字段结构与冻结提取不一致")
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
        raise ValueError("路径参数不能删除")
    path = extraction["path"]
    for key, node in _apply(
        extraction.get("path_params", {}), path_ops, parameter=True
    ).value.items():
        if node.literal:
            path = path.replace("{" + key + "}", str(node.value))
    if case.urlTemplate != path:
        raise ValueError("YAML 的 URL 与设计路径补丁不一致")

    for name in ("headers", "query"):
        expected = _apply(extraction.get(name, {}), patch.get(name, []), parameter=True)
        schema = {"required": [row["name"] for row in definition[name] if row.get("required")]}
        _check_value(
            getattr(case, name),
            expected,
            schema,
            negative=status == "4xx",
            headers=name == "headers",
        )

    body_type = definition["bodyType"]
    if case.bodyType != body_type or (body_type != "raw" and case.bodyText):
        raise ValueError("YAML 请求体类型或正文与冻结接口不一致")
    section = {"json": "json", "form": "data"}.get(body_type)
    if ({"json", "data"} - {section}) & patch.keys():
        raise ValueError("设计补丁与冻结请求体类型不一致")
    if body_type == "raw":
        if case.bodyText != extraction.get("data") or case.bodyText != definition["bodyText"]:
            raise ValueError("YAML 原始请求体与冻结提取不一致")
    elif section is not None:
        expected = _apply(extraction[section], patch.get(section, []))
        _check_value(
            case.bodyJson, expected, definition.get("bodySchema"), negative=status == "4xx"
        )
