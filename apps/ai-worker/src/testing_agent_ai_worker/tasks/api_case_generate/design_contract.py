"""API 用例设计产物契约与提取基线校验。

设计产物是提取产物与 YAML 生成之间的可审核中间层：每条用例必须引用提取基线中
存在的字段、类型或约束，并通过 JSON Patch 表达参数变异。本模块只做结构与业务
校验，不调用模型。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from copy import deepcopy
from typing import Any, Never

from testing_agent_ai_worker.tasks.api_case_generate.request_schema import (
    request_fields,
    request_schemas,
    validate_extracted_structure,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError
from testing_agent_ai_worker.tasks.runtime_json import strict_json as loads_strict_json

DESIGN_SCHEMA_VERSION = "api_test_design/1.0"

SECTIONS = ("headers", "path_params", "query", "json", "data")
REMOVABLE_SECTIONS = ("headers", "query", "json", "data")
BODY_SECTIONS = ("json", "data")
CATEGORIES = {"positive", "negative", "boundary"}
PRIORITIES = {"P0", "P1", "P2"}
BASIS_KINDS = {"positive", "required", "constraint", "type"}
UNCOVERED_KINDS = {"required", "constraint", "type"}
UNCOVERED_REASONS = {"soft_cap", "low_value", "duplicate", "not_verifiable"}
STATUS_CLASSES = {"2xx", "4xx"}
ASSERT_SOURCES = {"header", "body_jsonpath", "body_text"}
COMPARATORS = {
    "eq",
    "neq",
    "contains",
    "not_contains",
    "gt",
    "gte",
    "lt",
    "lte",
    "exists",
    "regex",
}

_TYPE_PREFIX = re.compile(r"^(string|integer|number|boolean|object|array)\b", re.IGNORECASE)
_BOUNDARY_CONSTRAINT = re.compile(
    r"^(minimum|maximum|minLength|maxLength|min|max)\s*:\s*(-?\d+(?:\.\d+)?)$",
    re.IGNORECASE,
)
_ENUM_CONSTRAINT = re.compile(r"\benum\s*:\s*([^#)\s]+)", re.IGNORECASE)
_FORMAT_CONSTRAINT = re.compile(r"\bformat\s*:\s*([A-Za-z0-9_.-]+)", re.IGNORECASE)
_JSON_PATH = re.compile(r"^\$(?:\.[A-Za-z0-9_-]+|\[\d+\])*$")


class DesignValidationError(ModelContractError):
    """设计产物不符合契约或无法由提取基线支撑。"""


def strict_json(raw: str) -> Any:
    """解析严格 JSON；拒绝重复键、NaN 和 Infinity。"""

    if not isinstance(raw, str):
        raise DesignValidationError("设计产物必须是 JSON 文本")
    try:
        return loads_strict_json(
            raw,
            duplicate_message="重复字段",
            constant_message="非法 JSON 数值",
        )
    except (TypeError, ValueError) as exc:
        raise DesignValidationError(f"设计产物必须是合法 JSON：{exc}") from exc


def parse_design_json(raw: str) -> dict[str, Any]:
    data = strict_json(raw)
    if not isinstance(data, dict):
        raise DesignValidationError("设计产物顶层必须是 JSON 对象")
    return data


def _fail(path: str, message: str) -> Never:
    raise DesignValidationError(f"{path}: {message}")


def _issue(path: str, message: str, issues: list[str] | None) -> None:
    if issues is None:
        _fail(path, message)
    issues.append(f"{path}: {message}")


def _object(value: Any, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        _fail(path, "必须是对象")
    return value


def _array(value: Any, path: str) -> list[Any]:
    if not isinstance(value, list):
        _fail(path, "必须是数组")
    return value


def _validated_rows[T](
    value: Any, path: str, validate: Callable[[Any, str], T], issues: list[str] | None
) -> tuple[list[T], list[Any] | None]:
    try:
        rows = _array(value, path)
    except DesignValidationError as exc:
        if issues is None:
            raise
        issues.append(str(exc))
        return [], None
    accepted = []
    rejected = []
    for index, row in enumerate(rows):
        try:
            accepted.append(validate(row, f"{path}[{index}]"))
        except DesignValidationError as exc:
            if issues is None:
                raise
            issues.append(str(exc))
            rejected.append(row)
    return accepted, rejected


def _possible_field_refs(
    bases: list[Any], baseline: dict[str, Any], refs: set[tuple[str, str]]
) -> set[tuple[str, str]]:
    if not refs:
        return set()
    possible = set()
    for basis in bases:
        if not isinstance(basis, dict):
            return refs
        section, field = basis.get("section"), basis.get("field")
        if not isinstance(section, str) or not isinstance(field, str):
            return refs
        try:
            _resolve_field(baseline, section, field, "basis")
        except DesignValidationError:
            return refs
        if (section, field) in refs:
            possible.add((section, field))
    return possible


def _possible_required_refs(
    rejected: list[Any] | None,
    baseline: dict[str, Any],
    refs: set[tuple[str, str]],
    *,
    cases: bool,
) -> set[tuple[str, str]]:
    if rejected is None:
        return refs
    known = BASIS_KINDS if cases else UNCOVERED_KINDS
    bases = []
    for row in rejected:
        basis = row.get("basis") if cases and isinstance(row, dict) else row
        candidate = basis.get("kind") if isinstance(basis, dict) else None
        if not isinstance(candidate, str) or candidate not in known or candidate == "required":
            bases.append(basis)
    return _possible_field_refs(bases, baseline, refs)


def _possibly_category(row: Any, category: str) -> bool:
    value = row.get("category") if isinstance(row, dict) else None
    return not isinstance(value, str) or value not in CATEGORIES or value == category


def _possibly_positive(rejected: list[Any] | None, *, has_patch: bool) -> bool:
    if rejected is None:
        return True
    for row in rejected:
        if not _possibly_category(row, "positive"):
            continue
        if not isinstance(row, dict):
            return True
        patch = row.get("patch")
        if patch is not None and not isinstance(patch, dict):
            return True
        if bool(patch) == has_patch:
            return True
    return False


def _text(value: Any, path: str, *, minimum: int = 1, maximum: int) -> str:
    if not isinstance(value, str):
        _fail(path, "必须是字符串")
    if not minimum <= len(value) <= maximum:
        _fail(path, f"长度必须在 {minimum}-{maximum} 之间")
    return value


def _pointer_tokens(pointer: Any, path: str) -> list[str]:
    if not isinstance(pointer, str) or not pointer.startswith("/") or pointer == "/":
        _fail(path, "必须是以 / 开头的相对 JSON Pointer")
    tokens = pointer[1:].split("/")
    for token in tokens:
        if re.search(r"~(?![01])", token):
            _fail(path, "JSON Pointer 转义非法")
    if any(not token for token in tokens):
        _fail(path, "JSON Pointer 不能包含空字段名")
    return [token.replace("~1", "/").replace("~0", "~") for token in tokens]


def _array_index(token: str) -> int | None:
    if not token.isdecimal():
        return None
    try:
        return int(token)
    except ValueError:
        # Python 拒绝超过十进制转换长度限制的索引。
        return None


def _resolve(root: Any, tokens: list[str]) -> tuple[bool, Any]:
    current = root
    for token in tokens:
        if isinstance(current, dict):
            if token not in current:
                return False, None
            current = current[token]
        elif isinstance(current, list):
            index = _array_index(token)
            if index is None or index >= len(current):
                return False, None
            current = current[index]
        else:
            return False, None
    return True, current


def _json_type(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if isinstance(value, list):
        return "array"
    if isinstance(value, dict):
        return "object"
    return "unknown"


def _type_matches(value: Any, declared: str) -> bool:
    actual = _json_type(value)
    declared = declared.lower()
    if declared == "number":
        return actual in {"integer", "number"}
    return actual == declared


def _declared_type(value: Any) -> str:
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    if isinstance(value, str):
        match = _TYPE_PREFIX.match(value.strip())
        return match.group(1).lower() if match else ""
    return ""


def _description(value: Any) -> str:
    if isinstance(value, str):
        return value
    return ""


_REQUIRED_MARKER = re.compile(r"(?<![非不])必传")


def _required(value: Any) -> bool:
    # 提取产物使用“必传/可选”或“[必传]”标记；“非必传”表示可选，不能按子串误判。
    return _REQUIRED_MARKER.search(_description(value)) is not None


def _normalized(text: str) -> str:
    return re.sub(r"\s+", "", text).casefold()


def _constraint_matches(value: Any, constraint: str) -> bool:
    description = _description(value)
    if not description:
        return False
    return constraint in description or _normalized(constraint) in _normalized(description)


def _enum_values(value: Any) -> list[str]:
    match = _ENUM_CONSTRAINT.search(_description(value))
    if match is None:
        return []
    return [item.strip() for item in match.group(1).split(",") if item.strip()]


def _format_value(value: Any) -> str:
    match = _FORMAT_CONSTRAINT.search(_description(value))
    return match.group(1) if match else ""


def _boundary(constraint: str) -> tuple[str, float] | None:
    match = _BOUNDARY_CONSTRAINT.match(constraint.strip())
    if match is None:
        return None
    return match.group(1).lower(), float(match.group(2))


def _section_value(interface: dict[str, Any], section: str) -> Any:
    return interface.get(section)


def _resolve_field(
    interface: dict[str, Any], section: str, field: str, path: str
) -> tuple[list[str], Any]:
    if section not in SECTIONS:
        _fail(path, f"section 必须是 {', '.join(SECTIONS)}")
    root = _section_value(interface, section)
    if root is None:
        _fail(path, f"提取产物不存在 {section} 分区")
    tokens = _pointer_tokens(field, path)
    found, value = _resolve(root, tokens)
    if not found:
        _fail(path, f"{section} 中的字段路径在提取产物中不存在")
    return tokens, value


def apply_patch_ops(
    interface: dict[str, Any],
    section: str,
    ops: list[Any],
    path: str,
) -> tuple[Any, bool]:
    """在提取基线上应用相对补丁；返回补丁后的分区值和是否有操作。"""

    if section in BODY_SECTIONS:
        other = "data" if section == "json" else "json"
        if section not in interface and other in interface:
            _fail(path, f"提取产物使用 {other} 请求体，不能对 {section} 打补丁")
        if section not in interface:
            _fail(path, f"提取产物不存在 {section} 分区")
    elif section not in interface:
        _fail(path, f"提取产物不存在 {section} 分区")
    base = deepcopy(interface[section])
    if not isinstance(base, (dict, list)):
        _fail(path, f"{section} 分区必须是对象或数组")
    current = base
    for index, raw in enumerate(ops):
        op_path = f"{path}[{index}]"
        op = _object(raw, op_path)
        if set(op) - {"op", "path", "value"}:
            _fail(op_path, "只支持 op/path/value")
        name = op.get("op")
        if not isinstance(name, str) or name not in {"add", "remove", "replace"}:
            _fail(f"{op_path}.op", "op 必须是 add/remove/replace")
        tokens = _pointer_tokens(op.get("path"), f"{op_path}.path")
        if section == "path_params" and len(tokens) != 1:
            _fail(op_path, "path_params 补丁路径必须指向单个参数")
        parent_found, parent = _resolve(current, tokens[:-1])
        if not parent_found:
            _fail(f"{op_path}.path", "补丁父容器不存在")
        last = tokens[-1]
        if name == "remove":
            if "value" in op:
                _fail(op_path, "remove 操作不能携带 value")
            if section == "path_params":
                _fail(op_path, "路径参数不能删除，请用 replace 设计非法值")
            if isinstance(parent, dict):
                if last not in parent:
                    _fail(op_path, "remove 目标不存在")
                del parent[last]
            elif isinstance(parent, list):
                position = _array_index(last)
                if position is None or position >= len(parent):
                    _fail(f"{op_path}.path", "remove 数组索引无效或越界")
                parent.pop(position)
            else:
                _fail(op_path, "补丁目标不是对象或数组")
            continue
        if "value" not in op:
            _fail(op_path, f"{name} 操作必须携带 value")
        value = deepcopy(op["value"])
        if isinstance(parent, dict):
            if name == "add" and last not in parent:
                _fail(op_path, "add 目标字段在提取产物中不存在，不能编造字段")
            if name == "replace" and last not in parent:
                _fail(op_path, "replace 目标不存在")
            parent[last] = value
        elif isinstance(parent, list):
            if last == "-":
                if name != "add":
                    _fail(op_path, "只有 add 支持 - 索引")
                parent.append(value)
            else:
                position = _array_index(last)
                if (
                    position is None
                    or position > len(parent)
                    or (name == "replace" and position == len(parent))
                ):
                    _fail(f"{op_path}.path", "数组索引无效或越界")
                if name == "add":
                    parent.insert(position, value)
                else:
                    parent[position] = value
        else:
            _fail(op_path, "补丁目标不是对象或数组")
    return current, True


def _collect_required(
    interface: dict[str, Any],
    sections: tuple[str, ...] = REMOVABLE_SECTIONS,
) -> list[tuple[str, str, str]]:
    """按指定分区收集必传字段：(section, field, description)。"""

    rows: list[tuple[str, str, str]] = []

    def walk(section: str, value: Any, tokens: list[str]) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                walk(section, item, [*tokens, str(key)])
            return
        if isinstance(value, list):
            for index, item in enumerate(value):
                walk(section, item, [*tokens, str(index)])
            return
        if _required(value):
            field = "/" + "/".join(token.replace("~", "~0").replace("/", "~1") for token in tokens)
            rows.append((section, field, _description(value)))

    for section in sections:
        if section in interface:
            walk(section, interface[section], [])
    return rows


def _collect_optional(
    interface: dict[str, Any], sections: tuple[str, ...] = REMOVABLE_SECTIONS
) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []

    def walk(section: str, value: Any, tokens: list[str]) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                walk(section, item, [*tokens, str(key)])
            return
        if isinstance(value, list):
            for index, item in enumerate(value):
                walk(section, item, [*tokens, str(index)])
            return
        if not _required(value):
            field = "/" + "/".join(token.replace("~", "~0").replace("/", "~1") for token in tokens)
            rows.append((section, field))

    for section in sections:
        if section in interface:
            walk(section, interface[section], [])
    return rows


def request_coverage(interface: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    """给普通来源的设计提示提供与校验器一致的可删除字段引用。"""
    coverage: dict[str, list[dict[str, str]]] = {"required": [], "optional": []}
    candidates = {
        "required": [(section, field) for section, field, _ in _collect_required(interface)],
        "optional": _collect_optional(interface),
    }
    for kind, refs in candidates.items():
        for section, field in refs:
            try:
                _resolve_field(interface, section, field, "requestCoverage")
            except DesignValidationError:
                continue
            coverage[kind].append({"section": section, "field": field})
    return coverage


def _validate_assertion(raw: Any, path: str) -> dict[str, Any]:
    item = _object(raw, path)
    if set(item) - {"assertSource", "targetExpr", "comparator", "expectedValue"}:
        _fail(path, "断言只支持 assertSource/targetExpr/comparator/expectedValue")
    source = item.get("assertSource")
    if not isinstance(source, str) or source not in ASSERT_SOURCES:
        _fail(f"{path}.assertSource", "assertSource 不允许为 status_code，且必须是受支持的来源")
    target = _text(item.get("targetExpr", ""), f"{path}.targetExpr", minimum=0, maximum=512)
    comparator = item.get("comparator")
    if not isinstance(comparator, str) or comparator not in COMPARATORS:
        _fail(f"{path}.comparator", "comparator 不受支持")
    expected = item.get("expectedValue")
    if not isinstance(expected, str):
        _fail(path, "expectedValue 必须是字符串")
    return {
        "assertSource": source,
        "targetExpr": target,
        "comparator": comparator,
        "expectedValue": expected,
    }


def _resolve_response_path(response: Any, target: str, path: str) -> None:
    if not _JSON_PATH.match(target):
        _fail(path, "body_jsonpath 只支持 $ 开头的简单路径")
    tokens = re.findall(r"\.([A-Za-z0-9_-]+)|\[(\d+)\]", target)
    flat = [key or index for key, index in tokens]
    found, _ = _resolve(response, flat)
    if not found:
        _fail(path, "断言字段不在提取产物的响应中")


def _validate_expected(
    raw: Any,
    path: str,
    *,
    category: str,
    response: Any,
) -> dict[str, Any]:
    expected = _object(raw, path)
    if set(expected) - {"statusClass", "assertions"}:
        _fail(path, "expected 只支持 statusClass/assertions")
    status_class = expected.get("statusClass")
    if not isinstance(status_class, str) or status_class not in STATUS_CLASSES:
        _fail(f"{path}.statusClass", "statusClass 必须是 2xx 或 4xx")
    assertions = _array(expected.get("assertions"), f"{path}.assertions")
    normalized = [
        _validate_assertion(item, f"{path}.assertions[{index}]")
        for index, item in enumerate(assertions)
    ]
    if len(normalized) > 2:
        _fail(path, "2xx 用例最多 2 条断言")
    if status_class == "4xx" and normalized:
        _fail(path, "4xx 用例不允许业务断言")
    if status_class == "2xx" and normalized:
        if response is None:
            _fail(path, "提取产物没有响应字段，不能声明业务断言")
        for index, item in enumerate(normalized):
            if item["assertSource"] == "body_jsonpath":
                _resolve_response_path(response, item["targetExpr"], f"{path}.assertions[{index}]")
    if category == "negative" and status_class != "4xx":
        _fail(path, "反向用例必须预期 4xx")
    if category == "positive" and status_class != "2xx":
        _fail(path, "正向用例必须预期 2xx")
    return {"statusClass": status_class, "assertions": normalized}


def _validate_basis(
    raw: Any,
    path: str,
    interface: dict[str, Any],
    required_refs: set[tuple[str, str]] | None,
) -> tuple[dict[str, Any], Any]:
    basis = _object(raw, path)
    if set(basis) - {"kind", "section", "field", "constraint"}:
        _fail(path, "basis 只支持 kind/section/field/constraint")
    kind = basis.get("kind")
    if not isinstance(kind, str) or kind not in BASIS_KINDS:
        _fail(f"{path}.kind", "kind 必须是 positive/required/constraint/type")
    section = basis.get("section")
    field = basis.get("field")
    constraint = basis.get("constraint")
    if (
        not isinstance(section, str)
        or not isinstance(field, str)
        or not isinstance(constraint, str)
    ):
        _fail(path, "section/field/constraint 必须是字符串")
    if kind == "positive":
        if section or field or constraint:
            _fail(path, "positive 依据的 section/field/constraint 必须为空")
        return {"kind": kind, "section": "", "field": "", "constraint": ""}, None
    _, value = _resolve_field(interface, section, field, path)
    if kind == "required":
        if constraint != "required":
            _fail(path, "required 依据的 constraint 必须是 required")
        required = _required(value) if required_refs is None else (section, field) in required_refs
        if not required:
            _fail(
                path,
                "字段在提取产物中未标记必传"
                if required_refs is None
                else "冻结定义未要求此字段必传",
            )
    elif kind == "constraint":
        if not constraint:
            _fail(path, "constraint 依据必须提供约束原文")
        if not _constraint_matches(value, constraint):
            _fail(path, "字段描述不包含该约束")
    else:
        if not constraint:
            _fail(path, "type 依据必须提供类型名")
        if _declared_type(value).casefold() != constraint.casefold():
            _fail(path, "字段类型与 type 依据不一致")
    return {
        "kind": kind,
        "section": section,
        "field": field,
        "constraint": constraint,
    }, value


def _validate_patch(
    raw: Any,
    path: str,
    interface: dict[str, Any],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
    if raw is None:
        return {}, {}
    patch = _object(raw, path)
    if set(patch) - set(SECTIONS):
        _fail(path, f"patch 只支持 {', '.join(SECTIONS)}")
    if "json" in patch and "data" in patch:
        _fail(path, "patch 不能同时包含 json 和 data")
    normalized: dict[str, list[dict[str, Any]]] = {}
    patched: dict[str, Any] = {}
    for section, raw_ops in patch.items():
        ops = _array(raw_ops, f"{path}.{section}")
        if not ops:
            _fail(f"{path}.{section}", "补丁操作不能为空")
        normalized[section] = []
        for index, item in enumerate(ops):
            op = _object(item, f"{path}.{section}[{index}]")
            if set(op) - {"op", "path", "value"}:
                _fail(f"{path}.{section}[{index}]", "只支持 op/path/value")
            normalized[section].append(deepcopy(op))
        patched[section], _ = apply_patch_ops(
            interface, section, normalized[section], f"{path}.{section}"
        )
    return normalized, patched


def _patch_ops(patch: dict[str, list[dict[str, Any]]], section: str) -> list[dict[str, Any]]:
    return patch.get(section, [])


def _all_patch_ops(patch: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    return [op for ops in patch.values() for op in ops]


def _single_value_op(
    patch: dict[str, list[dict[str, Any]]],
    section: str,
    field: str,
    path: str,
    *,
    allowed: set[str],
) -> Any:
    matches = [
        op
        for op in _patch_ops(patch, section)
        if op.get("path") == field and op.get("op") in allowed
    ]
    if len(matches) != 1:
        _fail(path, f"补丁必须在 {section}{field} 上包含一个 {sorted(allowed)} 操作")
    return matches[0].get("value")


def _validate_boundary_value(
    path: str,
    constraint: str,
    value: Any,
    status_class: str,
) -> None:
    parsed = _boundary(constraint)
    if parsed is None:
        _fail(path, "边界用例只支持 minimum/maximum/minLength/maxLength 约束")
    name, bound = parsed
    if name in {"min", "max"}:
        if isinstance(value, str):
            name = "minLength" if name == "min" else "maxLength"
        elif isinstance(value, (int, float)) and not isinstance(value, bool):
            name = "minimum" if name == "min" else "maximum"
        else:
            _fail(path, "边界补丁值必须是数字或字符串")
    if name in {"minimum", "maximum"}:
        if isinstance(value, bool) or not isinstance(value, (float, int)):
            _fail(path, "数值边界的补丁值必须是数字")
        inside = value >= bound if name == "minimum" else value <= bound
        adjacent = value == bound - 1 if name == "minimum" else value == bound + 1
        if status_class == "2xx":
            if value != bound:
                _fail(path, "边界内用例必须取恰好等于边界值")
        elif inside or (isinstance(value, int) and not adjacent):
            _fail(path, "越界用例必须取边界外相邻值")
    else:
        if not isinstance(value, str):
            _fail(path, "长度边界的补丁值必须是字符串")
        length = len(value)
        inside = length >= bound if name == "minLength" else length <= bound
        adjacent = length == bound - 1 if name == "minLength" else length == bound + 1
        if status_class == "2xx":
            if length != bound:
                _fail(path, "边界内用例必须取恰好等于边界长度")
        elif inside or not adjacent:
            _fail(path, "越界用例必须取边界外相邻长度")


def _validate_case(
    raw: Any,
    path: str,
    interface: dict[str, Any],
    schemas: dict | None,
    required_refs: set[tuple[str, str]] | None,
    issues: list[str] | None,
) -> tuple[dict[str, Any], bool]:
    case = _object(raw, path)
    allowed = {"id", "title", "category", "priority", "intent", "basis", "patch", "expected"}
    if set(case) - allowed:
        _fail(path, "用例包含不支持的字段")
    for key in sorted(allowed - {"patch"}):
        if key not in case:
            _fail(path, f"缺少字段 {key}")
    case_id = _text(case["id"], f"{path}.id", maximum=100)
    title = _text(case["title"], f"{path}.title", maximum=120)
    category = case["category"]
    if not isinstance(category, str) or category not in CATEGORIES:
        _fail(f"{path}.category", "category 必须是 positive/negative/boundary")
    priority = case["priority"]
    if not isinstance(priority, str) or priority not in PRIORITIES:
        _fail(f"{path}.priority", "priority 必须是 P0/P1/P2")
    intent = _text(case["intent"], f"{path}.intent", maximum=512)
    basis, field_value = _validate_basis(case["basis"], f"{path}.basis", interface, required_refs)
    patch, patched = _validate_patch(case.get("patch"), f"{path}.patch", interface)
    expected = _validate_expected(
        case["expected"],
        f"{path}.expected",
        category=category,
        response=interface.get("response"),
    )
    status_class = expected["statusClass"]
    if schemas is not None and status_class == "2xx":
        for section, value in patched.items():
            validate_extracted_structure(value, schemas.get(section), headers=section == "headers")
    removes_optional = False
    if basis["kind"] == "positive":
        if category != "positive":
            _fail(path, "positive 依据只能用于正向用例")
        removed_required = []
        for section, ops in patch.items():
            if any(op["op"] != "remove" for op in ops):
                _fail(path, "正向用例只允许删除可选字段")
            if schemas is None:
                for op in ops:
                    _, target = _resolve_field(interface, section, op["path"], path)
                    if _required(target):
                        if issues is None:
                            _fail(path, "正向用例不能删除必传字段")
                        removed_required.append(f"{section}{op['path']}")
                    else:
                        removes_optional = True
        if removed_required:
            fields = ", ".join(removed_required)
            _issue(path, f"正向用例不能删除必传字段：{fields}", issues)
    elif basis["kind"] == "required":
        if category != "negative" or status_class != "4xx":
            _fail(path, "必填缺失必须是反向 4xx 用例")
        section, field = basis["section"], basis["field"]
        if section == "path_params":
            _fail(
                path, f"路径参数不能删除（{section}{field}），非法值用例请按类型或约束执行 replace"
            )
        operations = [
            (patch_section, op["path"], op["op"])
            for patch_section, ops in patch.items()
            for op in ops
        ]
        target = (section, field, "remove")
        if target not in operations:
            _fail(path, f"必填缺失用例必须对 {section}{field} 执行 remove")
        operations.remove(target)
        if operations:
            extra = ", ".join(
                f"{patch_section}{pointer} ({op})"
                if _resolve(interface[patch_section], _pointer_tokens(pointer, path))[0]
                else f"{patch_section} ({op})"
                for patch_section, pointer, op in operations
            )
            _fail(path, f"必填缺失用例只能删除 {section}{field}，多余操作：{extra}")
    elif basis["kind"] == "type":
        if category != "negative" or status_class != "4xx":
            _fail(path, "类型非法必须是反向 4xx 用例")
        wrong = _single_value_op(
            patch,
            basis["section"],
            basis["field"],
            path,
            allowed={"add", "replace"},
        )
        if len(_all_patch_ops(patch)) != 1:
            _fail(path, "类型非法用例只能修改目标字段")
        if _type_matches(wrong, basis["constraint"]):
            _fail(path, "类型非法用例的补丁值仍符合字段类型")
    else:
        if category == "boundary":
            if status_class not in STATUS_CLASSES:
                _fail(path, "边界用例必须预期 2xx 或 4xx")
            value = _single_value_op(
                patch,
                basis["section"],
                basis["field"],
                path,
                allowed={"add", "replace"},
            )
            if len(_all_patch_ops(patch)) != 1:
                _fail(path, "边界用例只能修改目标字段")
            _validate_boundary_value(path, basis["constraint"], value, status_class)
        elif category == "negative":
            if status_class != "4xx":
                _fail(path, "约束非法必须是反向 4xx 用例")
            patch_value = _single_value_op(
                patch,
                basis["section"],
                basis["field"],
                path,
                allowed={"add", "replace"},
            )
            if len(_all_patch_ops(patch)) != 1:
                _fail(path, "约束非法用例只能修改目标字段")
            enum_values = _enum_values(field_value)
            if enum_values:
                if any(str(item) == str(patch_value) for item in enum_values):
                    _fail(path, "枚举非法用例的补丁值仍在枚举范围内")
            elif _format_value(field_value):
                if not isinstance(patch_value, str):
                    _fail(path, "格式非法用例的补丁值必须是字符串")
            else:
                _fail(path, "约束非法只支持 enum 或 format 约束")
        else:
            _fail(path, "constraint 依据只能用于反向或边界用例")
    normalized = {
        "id": case_id,
        "title": title,
        "category": category,
        "priority": priority,
        "intent": intent,
        "basis": basis,
        "patch": patch,
        "expected": expected,
    }
    return normalized, removes_optional


def _validate_uncovered(
    raw: Any,
    path: str,
    interface: dict[str, Any],
    required_refs: set[tuple[str, str]] | None,
) -> dict[str, Any]:
    item = _object(raw, path)
    if set(item) - {"kind", "section", "field", "constraint", "reason"}:
        _fail(path, "uncovered 包含不支持的字段")
    for key in ("kind", "section", "field", "constraint", "reason"):
        if key not in item:
            _fail(path, f"缺少字段 {key}")
    kind = item["kind"]
    if not isinstance(kind, str) or kind not in UNCOVERED_KINDS:
        _fail(f"{path}.kind", "kind 必须是 required/constraint/type")
    section = item["section"]
    field = item["field"]
    constraint = item["constraint"]
    if not all(isinstance(value, str) for value in (section, field, constraint)):
        _fail(path, "section/field/constraint 必须是字符串")
    reason = item["reason"]
    if not isinstance(reason, str) or reason not in UNCOVERED_REASONS:
        _fail(f"{path}.reason", "reason 不受支持")
    _, value = _resolve_field(interface, section, field, path)
    if kind == "required":
        required = _required(value) if required_refs is None else (section, field) in required_refs
        if constraint != "required" or not required:
            _fail(path, "uncovered 必填引用无效")
    elif kind == "constraint":
        if not constraint or not _constraint_matches(value, constraint):
            _fail(path, "uncovered 约束引用无效")
    elif _declared_type(value).casefold() != constraint.casefold():
        _fail(path, "uncovered 类型引用无效")
    return {
        "kind": kind,
        "section": section,
        "field": field,
        "constraint": constraint,
        "reason": reason,
    }


def _same_reference(left: dict[str, Any], right: dict[str, Any]) -> bool:
    return (
        left["kind"] == right["kind"]
        and left["section"] == right["section"]
        and left["field"] == right["field"]
        and _normalized(left["constraint"]) == _normalized(right["constraint"])
    )


def _matched_fields(baseline: dict, schemas: dict) -> dict[tuple[str, str], bool]:
    return {
        (section, pointer): required
        for section, schema in schemas.items()
        if section != "path_params"
        for pointer, required in request_fields(
            baseline.get(section), schema, headers=section == "headers"
        )
        if section not in {"headers", "query"} or pointer.count("/") == 1
    }


def _matched_minimum(case: dict, baseline: dict, schemas: dict, path: str) -> bool:
    remaining = {
        **baseline,
        **{
            section: apply_patch_ops(baseline, section, ops, path)[0]
            for section, ops in case["patch"].items()
        },
    }
    return all(_matched_fields(remaining, schemas).values())


def _validate_interface(
    name: str,
    raw: Any,
    baseline: dict[str, Any],
    schemas: dict | None,
    *,
    frozen_ordinary: bool,
    issues: list[str] | None,
) -> dict[str, Any]:
    path = f"interfaces.{name}"
    item = _object(raw, path)
    if set(item) - {"method", "path", "cases", "uncovered"}:
        _issue(path, "接口设计包含不支持的字段", issues)
    method = item.get("method")
    if not isinstance(method, str) or method != baseline.get("method"):
        _issue(path, "method 必须与提取产物一致", issues)
    route = item.get("path")
    if not isinstance(route, str) or route != baseline.get("path"):
        _issue(path, "path 必须与提取产物一致", issues)
    frozen_fields = _matched_fields(baseline, schemas) if schemas is not None else {}
    frozen_required = {ref for ref, required in frozen_fields.items() if required}
    required_refs = frozen_required if schemas is not None else None
    case_rows, rejected_cases = _validated_rows(
        item.get("cases"),
        f"{path}.cases",
        lambda row, row_path: _validate_case(
            row, row_path, baseline, schemas, required_refs, issues
        ),
        issues,
    )
    if item.get("cases") == []:
        _issue(f"{path}.cases", "接口用例不能为空", issues)
    normalized_cases = [case for case, _ in case_rows]
    uncovered, rejected_uncovered = _validated_rows(
        item.get("uncovered", []),
        f"{path}.uncovered",
        lambda row, row_path: _validate_uncovered(row, row_path, baseline, required_refs),
        issues,
    )

    positives = [case for case in normalized_cases if case["category"] == "positive"]
    possibly_full = _possibly_positive(rejected_cases, has_patch=False)
    possibly_minimum = _possibly_positive(rejected_cases, has_patch=True)
    if not positives and not possibly_full and not possibly_minimum:
        _issue(path, "每个接口至少需要一条正向用例", issues)
    elif not possibly_full and not any(not case["patch"] for case in positives):
        _issue(path, "每个接口至少需要一条全参数正向用例", issues)
    if schemas is None:
        optional = bool(_collect_optional(baseline))
        has_minimum = any(removes_optional for _, removes_optional in case_rows)
        required_refs = {(section, field) for section, field, _ in _collect_required(baseline)}
    else:
        optional = len(frozen_required) < len(frozen_fields)
        has_minimum = optional and any(
            case["patch"] and _matched_minimum(case, baseline, schemas, path) for case in positives
        )
    if optional and not has_minimum and not possibly_minimum:
        _issue(path, "存在可选字段时需要一条仅必填最小参数正向用例", issues)

    required_cases = [case for case in normalized_cases if case["basis"]["kind"] == "required"]
    if len(required_cases) > 3:
        _issue(path, "每个接口最多 3 条必填缺失用例", issues)
    if not required_refs and required_cases:
        _issue(path, "没有必传字段时不能设计必填缺失用例", issues)
    covered_required = {
        (case["basis"]["section"], case["basis"]["field"]) for case in required_cases
    }
    missing_required = required_refs - covered_required
    uncovered_required = {
        (row["section"], row["field"]) for row in uncovered if row["kind"] == "required"
    }
    legacy_path_coverage = False
    if (
        frozen_ordinary
        and len(required_refs) <= 3
        and required_cases
        and missing_required
        and missing_required <= uncovered_required
    ):
        old_path_refs = {
            (section, field) for section, field, _ in _collect_required(baseline, ("path_params",))
        }
        # Older approved designs counted required paths toward the cap.
        legacy_path_coverage = (
            len(required_refs | old_path_refs) > 3
            and old_path_refs <= uncovered_required
            and (has_minimum or not _collect_optional(baseline, ("path_params",)))
        )
    # 可定位的无效条目只影响自身引用的覆盖。
    pending_cases = _possible_required_refs(rejected_cases, baseline, missing_required, cases=True)
    untested = missing_required - pending_cases
    pending_uncovered = _possible_required_refs(
        rejected_uncovered, baseline, required_refs, cases=False
    )
    needs_case_selection = len(required_refs) > 3 and not required_cases and not pending_cases
    missing_cases = (
        untested
        and (len(required_refs) <= 3 or needs_case_selection)
        and (not frozen_ordinary or not pending_uncovered)
        and not legacy_path_coverage
    )
    if missing_cases:
        fields = ", ".join(f"{section}{field}" for section, field in sorted(untested))
        if schemas is None and len(required_refs) > 3:
            _issue(
                path, f"从 {fields} 中选择 1 至 3 项设计必填缺失用例，其余写入 uncovered", issues
            )
        else:
            _issue(path, f"缺少必填缺失用例：{fields}", issues)
    if not missing_required and len(required_refs) > 3 and len(required_cases) != 3:
        _issue(path, "必传字段超过 3 个时必须取前 3 个字段设计缺失用例", issues)
    unreported = untested - uncovered_required - pending_uncovered
    if not missing_cases and len(required_cases) <= 3 < len(required_refs) and unreported:
        refs = sorted(unreported)
        fields = ", ".join(f"{section}{field}" for section, field in refs)
        if not required_cases:
            message = (
                f"下列必填字段没有缺失用例或 uncovered：{fields}。缺失用例补齐后按上限记录余项"
            )
        else:
            message = f"超出上限的必填约束必须写入 uncovered，缺少：{fields}"
        if issues is not None and required_cases:
            rows = [
                {
                    "kind": "required",
                    "section": section,
                    "field": field,
                    "constraint": "required",
                    "reason": "soft_cap",
                }
                for section, field in refs
            ]
            message += "。保留已覆盖的缺失用例，向 uncovered 补入 " + json.dumps(
                rows, ensure_ascii=False, separators=(",", ":")
            )
        _issue(path, message, issues)

    type_cases = [case for case in normalized_cases if case["basis"]["kind"] == "type"]
    if len(type_cases) > 1:
        _issue(path, "每个接口最多 1 条类型非法用例", issues)
    enum_format_cases = [
        case
        for case in normalized_cases
        if case["basis"]["kind"] == "constraint"
        and case["category"] == "negative"
        and (
            _enum_values(
                _resolve_field(
                    baseline,
                    case["basis"]["section"],
                    case["basis"]["field"],
                    path,
                )[1]
            )
            or _format_value(
                _resolve_field(
                    baseline,
                    case["basis"]["section"],
                    case["basis"]["field"],
                    path,
                )[1]
            )
        )
    ]
    if len(enum_format_cases) > 2:
        _issue(path, "枚举与格式非法合计最多 2 条", issues)

    boundary_groups: dict[tuple[str, str, str], set[str]] = {}
    for case in normalized_cases:
        if case["category"] != "boundary":
            continue
        constraint = case["basis"]["constraint"]
        if _boundary(constraint) is None:
            _fail(path, "边界用例只支持 minimum/maximum/minLength/maxLength 约束")
        key = (case["basis"]["section"], case["basis"]["field"], _normalized(constraint))
        boundary_groups.setdefault(key, set()).add(case["expected"]["statusClass"])
    if len(boundary_groups) > 2:
        _issue(path, "每个接口最多选择 2 个约束做边界", issues)
    incomplete_boundaries = {
        (section, field)
        for (section, field, _), statuses in boundary_groups.items()
        if statuses != {"2xx", "4xx"}
    }
    pending_boundaries = (
        incomplete_boundaries
        if rejected_cases is None
        else _possible_field_refs(
            [
                row.get("basis") if isinstance(row, dict) else None
                for row in rejected_cases
                if _possibly_category(row, "boundary")
            ],
            baseline,
            incomplete_boundaries,
        )
    )
    missing_boundaries = incomplete_boundaries - pending_boundaries
    if missing_boundaries:
        message = "每个边界约束必须同时包含边界内 2xx 和越界 4xx 用例"
        if issues is not None:
            fields = ", ".join(f"{section}{field}" for section, field in sorted(missing_boundaries))
            message += f"，缺少成对用例：{fields}"
        _issue(path, message, issues)

    covered_refs = [
        {
            "kind": case["basis"]["kind"],
            "section": case["basis"]["section"],
            "field": case["basis"]["field"],
            "constraint": case["basis"]["constraint"],
        }
        for case in normalized_cases
        if case["basis"]["kind"] != "positive"
    ]
    for row in uncovered:
        if any(_same_reference(row, covered) for covered in covered_refs):
            _issue(path, f"uncovered 引用已被用例覆盖：{row['field']}", issues)

    return {
        "method": method,
        "path": route,
        "cases": normalized_cases,
        "uncovered": uncovered,
    }


def validate_design_object(
    design: Any,
    extraction: dict[str, Any],
    *,
    definitions: dict | None = None,
    frozen: bool = False,
    collect_issues: bool = False,
) -> dict[str, Any]:
    """校验并规范化设计。批修复可聚合问题，生成阶段以 frozen=True 重验已审核设计。"""

    if not isinstance(design, dict):
        _fail("design", "顶层必须是 JSON 对象")
    if set(design) - {"schemaVersion", "interfaces"}:
        _fail("design", "顶层只支持 schemaVersion 和 interfaces")
    if design.get("schemaVersion") != DESIGN_SCHEMA_VERSION:
        _fail("schemaVersion", f"必须是 {DESIGN_SCHEMA_VERSION}")
    interfaces = _object(design.get("interfaces"), "interfaces")
    issues = [] if collect_issues else None
    if not interfaces:
        _issue("interfaces", "不能为空", issues)
    expected = set(extraction)
    actual = set(interfaces)
    if actual != expected:
        missing = sorted(expected - actual)
        _issue(
            "interfaces",
            f"接口集合必须与提取产物一致（缺少 {missing or '无'}，多出 {len(actual - expected)} 个）",
            issues,
        )
    ids: dict[str, str] = {}
    titles: dict[str, str] = {}
    normalized: dict[str, Any] = {}
    for name, raw in interfaces.items():
        if name not in expected:
            continue
        baseline = extraction[name]
        if not isinstance(baseline, dict):
            _issue(f"interfaces.{name}", "提取产物接口配置必须是对象", issues)
            continue
        definition = definitions[name] if definitions is not None else None
        if definition is not None and definition["bodyType"] == "raw":
            baseline = {section: value for section, value in baseline.items() if section != "data"}
        try:
            item = _validate_interface(
                name,
                raw,
                baseline,
                request_schemas(definition) if definition is not None else None,
                frozen_ordinary=frozen and definition is None,
                issues=issues,
            )
        except DesignValidationError as exc:
            if issues is None:
                raise
            issues.append(str(exc))
            continue
        for case in item["cases"]:
            if case["id"] in ids:
                _issue(
                    f"interfaces.{name}",
                    f"用例 id 重复（已用于 {ids[case['id']]}）",
                    issues,
                )
            ids.setdefault(case["id"], name)
            folded = case["title"].strip().casefold()
            if folded in titles:
                _issue(
                    f"interfaces.{name}",
                    f"用例 title 重复（已用于 {titles[folded]}）",
                    issues,
                )
            titles.setdefault(folded, name)
        normalized[name] = item
    if issues:
        raise DesignValidationError("\n".join(issues))
    return {"schemaVersion": DESIGN_SCHEMA_VERSION, "interfaces": normalized}


def validate_design_json(
    raw: str, extraction: dict[str, Any], *, collect_issues: bool = False
) -> dict[str, Any]:
    design = parse_design_json(raw)
    return validate_design_object(design, extraction, collect_issues=collect_issues)


def canonical_design(design: dict[str, Any]) -> str:
    return json.dumps(design, ensure_ascii=False)


def pointer_tokens(pointer: Any, path: str = "path") -> list[str]:
    """公开的相对 JSON Pointer 解析，供生成对齐校验复用。"""

    return _pointer_tokens(pointer, path)


def resolve_pointer(root: Any, tokens: list[str]) -> tuple[bool, Any]:
    """按已解析的令牌定位值，返回 (是否存在, 父容器)。"""

    return _resolve(root, tokens)
