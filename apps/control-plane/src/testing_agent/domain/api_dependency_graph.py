"""Compile checked graph steps to frozen API collection requests."""

import json
import math
import re
from collections import defaultdict
from collections.abc import Iterator
from graphlib import CycleError, TopologicalSorter
from typing import Any

from testing_agent.schemas.api_dependency_graph import (
    DependencyGraph,
    GraphScenario,
    GraphValidation,
    ScenarioAssertRule,
    ScenarioBinding,
    ScenarioCollectionItem,
    ScenarioExtractRule,
    ScenarioGap,
    ScenarioRequest,
    ScenarioValidation,
)

CAPABILITY = "api_dependency_graph/1.0"
SCALAR_TYPES = {"string", "integer", "number", "boolean"}
BUSINESS_PRECONDITION = "unverified_business_precondition"
RUNTIME_STATE_GAPS = {"missing_state_condition", "cross_request_state", "runtime_state_unverified"}
STATE_GAP_CODES = RUNTIME_STATE_GAPS | {BUSINESS_PRECONDITION}
INTERFACE_CHOICE_GAPS = {
    "missing_interface",
    "ambiguous_interface",
    "match_conflict",
    "direct_reference_unresolved",
    "repository_search_incomplete",
    "limit_reached",
}
PATH_PARAM = re.compile(r"\{([^{}]+)\}")
BAD_POINTER_ESCAPE = re.compile(r"~(?![01])")


def pointer_parts(pointer: str) -> tuple[str, ...]:
    if not pointer.startswith("/") or BAD_POINTER_ESCAPE.search(pointer):
        return ()
    return tuple(part.replace("~1", "/").replace("~0", "~") for part in pointer[1:].split("/"))


def pointer_text(parts: tuple[str, ...]) -> str:
    return "/" + "/".join(part.replace("~", "~0").replace("/", "~1") for part in parts)


def response_fields(
    schema: Any, path: tuple[str, ...] = ()
) -> Iterator[tuple[tuple[str, ...], str]]:
    if len(path) >= 16:
        return
    shape = flatten_schema(schema)
    kind = shape.get("type")
    if path and isinstance(kind, str) and kind in SCALAR_TYPES:
        yield path, kind
    if isinstance(properties := shape.get("properties"), dict):
        for key, field in properties.items():
            yield from response_fields(field, (*path, key))
    if kind == "array":
        yield from response_fields(shape.get("items"), (*path, "0"))


def scalar_type(value: Any) -> str:
    return {str: "string", int: "integer", float: "number", bool: "boolean"}.get(type(value), "")


def compatible_type(source: str, target: str) -> bool:
    return source in SCALAR_TYPES and (
        source == target or (source == "integer" and target == "number")
    )


def compatible_binding_type(source: str, target: str, path: tuple[str, ...]) -> bool:
    return compatible_type(source, target) or (
        source in SCALAR_TYPES
        and target == "string"
        and path[:1] in {("path",), ("query",), ("header",)}
    )


def flatten_schema(schema: Any) -> dict[str, Any]:
    if not isinstance(schema, dict):
        return {}
    raw_properties = schema.get("properties")
    properties = dict(raw_properties) if isinstance(raw_properties, dict) else {}
    raw_required = schema.get("required")
    required = list(raw_required) if isinstance(raw_required, list) else []
    result = {key: schema[key] for key in ("type", "items") if key in schema}
    branches = schema.get("allOf")
    for item in branches if isinstance(branches, list) else []:
        branch = flatten_schema(item)
        for key, field in branch.get("properties", {}).items():
            properties[key] = {"allOf": [properties[key], field]} if key in properties else field
        required.extend(branch.get("required", []))
        for key in ("type", "items"):
            if key in branch:
                if key == "type" and key in result and result[key] != branch[key]:
                    result[key] = "unsupported"
                result.setdefault(key, branch[key])
    result["properties"] = properties
    result["required"] = required
    return result


def response_type(definition: dict[str, Any], pointer: str) -> str:
    parts = pointer_parts(pointer)
    schema = definition.get("responseSchema")
    if not parts:
        return ""
    for part in parts:
        schema = flatten_schema(schema)
        properties = schema.get("properties")
        if isinstance(properties, dict) and part in properties:
            schema = properties[part]
        elif schema.get("type") == "array" and re.fullmatch(r"0|[1-9][0-9]*", part):
            schema = schema.get("items")
        else:
            return ""
    return str(flatten_schema(schema).get("type", ""))


def target_parts(pointer: str) -> tuple[str, ...]:
    parts = pointer_parts(pointer)
    if len(parts) == 2 and parts[0] == "header":
        return ("header", parts[1].lower())
    return parts


def body_fields(
    schema: Any, prefix: tuple[str, ...], active: set[tuple[str, ...]], required: bool
) -> dict[tuple[str, ...], tuple[str, bool]]:
    schema = flatten_schema(schema)
    properties = schema.get("properties")
    kind = schema.get("type", "object" if properties else "")
    if prefix in active or kind != "object" or not isinstance(properties, dict):
        return {prefix: (str(kind), required)}
    used = required or any(path[: len(prefix)] == prefix for path in active)
    names = schema.get("required")
    mandatory = (
        set(name for name in names if isinstance(name, str)) if isinstance(names, list) else set()
    )
    fields = {}
    for name in dict.fromkeys([*properties, *sorted(mandatory)]):
        path = (*prefix, name)
        fields.update(body_fields(properties.get(name), path, active, used and name in mandatory))
    return fields


def request_fields(
    definition: dict[str, Any], active: set[tuple[str, ...]]
) -> dict[tuple[str, ...], tuple[str, bool]]:
    fields: dict[tuple[str, ...], tuple[str, bool]] = {}
    for group, key in (("path", "pathParams"), ("query", "query"), ("header", "headers")):
        for parameter in definition[key]:
            if not parameter.get("enabled", True):
                continue
            name = parameter["name"].lower() if group == "header" else parameter["name"]
            fields[group, name] = (
                parameter.get("type", "string"),
                group == "path" or parameter.get("required", False),
            )
    for name in PATH_PARAM.findall(definition["fullPath"]):
        fields.setdefault(("path", name), ("string", True))
    if definition["bodyType"] in {"json", "form"}:
        fields.update(body_fields(definition.get("bodySchema"), ("body",), active, True))
    # A single OpenAPI security alternative is unambiguous. Multiple alternatives
    # need the library to specify the effective headers/parameters first.
    security = definition.get("security")
    if isinstance(security, list) and len(security) == 1 and isinstance(security[0], dict):
        schemes = definition.get("securitySchemes") or {}
        for name in security[0]:
            scheme = schemes.get(name) or {}
            if scheme.get("type") in {"http", "oauth2", "openIdConnect"}:
                fields["header", "authorization"] = ("string", True)
            elif (
                scheme.get("type") == "apiKey"
                and scheme.get("in") in {"query", "header"}
                and isinstance(api_key := scheme.get("name"), str)
                and api_key
            ):
                location = scheme["in"]
                fields[location, api_key.lower() if location == "header" else api_key] = (
                    "string",
                    True,
                )
            else:
                fields["security", name] = ("", True)
    elif security:
        fields["security", "alternatives"] = ("", True)
    return fields


def compile_scenario(
    scenario: GraphScenario,
    definitions: dict[str, dict[str, Any]],
    unresolved: list[ScenarioGap],
    *,
    allow_stale_reviews: bool,
) -> tuple[ScenarioValidation, list[ScenarioCollectionItem]]:
    steps = {step.step_id: step for step in scenario.steps}
    gaps: list[ScenarioGap] = []
    invalid = False

    def gap(
        code: str,
        detail: str,
        *,
        step: str | None = None,
        edge: str | None = None,
        field: str | None = None,
        constraint_id: str | None = None,
        reject: bool = False,
    ) -> None:
        nonlocal invalid
        invalid |= reject
        gaps.append(
            ScenarioGap(
                code=code,
                detail=detail,
                step_id=step,
                dependency_id=edge,
                field=field,
                constraint_id=constraint_id,
            )
        )

    if len(steps) != len(scenario.steps):
        gap("duplicate_step", "步骤标识重复", reject=True)
    if scenario.target_step_id not in steps:
        gap("missing_target", "请选择目标步骤", reject=scenario.target_step_id is not None)
    parents: dict[str, list[str]] = {step: [] for step in steps}
    edge_ids = set()
    edge_keys = set()
    sources: dict[str, dict[tuple[str, ...], tuple[str, str | None, str]]] = defaultdict(dict)
    definitions_by_step = {}
    extracts: dict[str, list[ScenarioExtractRule]] = defaultdict(list)
    asserts: dict[str, list[ScenarioAssertRule]] = defaultdict(list)
    verified_preconditions: set[tuple[str, str]] = set()
    for step in scenario.steps:
        definition = definitions.get(step.interface_id)
        if definition is None:
            gap("interface_unavailable", "步骤接口不可用", step=step.step_id)
        elif (step.record_version, step.definition_digest) != (
            definition["recordVersion"],
            definition["definitionDigest"],
        ):
            gap("definition_changed", "接口定义已变化，请复核步骤和字段", step=step.step_id)
        else:
            definitions_by_step[step.step_id] = definition

    def add_source(step: str, pointer: str, value: tuple[str, str | None, str]) -> None:
        path = target_parts(pointer)
        if path in sources[step]:
            gap(
                "conflicting_sources",
                "请求字段有多个输入来源",
                step=step,
                field=pointer,
                reject=True,
            )
        sources[step][path] = value

    for edge in scenario.dependencies:
        start, end = edge.from_step_id, edge.to_step_id
        key = (
            start,
            end,
            edge.kind,
            edge.binding.to_pointer
            if edge.binding
            else edge.condition.pointer
            if edge.condition
            else "",
        )
        if edge.dependency_id in edge_ids or key in edge_keys:
            gap("duplicate_dependency", "依赖重复", edge=edge.dependency_id, reject=True)
        edge_ids.add(edge.dependency_id)
        edge_keys.add(key)
        if start == end or start not in steps or end not in steps:
            gap(
                "invalid_dependency",
                "依赖必须连接场景中两个不同步骤",
                edge=edge.dependency_id,
                reject=True,
            )
            continue
        parents[end].append(start)
        if (edge.binding and edge.kind != "data") or (edge.condition and edge.kind != "state"):
            gap("invalid_dependency", "依赖配置和类型不一致", edge=edge.dependency_id, reject=True)
            continue
        source = definitions_by_step.get(start)
        if edge.kind == "state":
            condition = edge.condition
            if condition is None:
                gap(
                    "missing_state_condition",
                    "请确认响应字段及目标状态",
                    step=start,
                    edge=edge.dependency_id,
                )
            elif source is not None:
                kind = response_type(source, condition.pointer)
                if not compatible_type(scalar_type(condition.equals), kind) or (
                    type(condition.equals) is float and not math.isfinite(condition.equals)
                ):
                    gap(
                        "invalid_state_condition",
                        "状态字段或比较值与响应定义不符",
                        step=start,
                        edge=edge.dependency_id,
                        field=condition.pointer,
                        reject=True,
                    )
                else:
                    if condition.constraint_id:
                        verified_preconditions.add((end, condition.constraint_id))
                    asserts[start].append(
                        ScenarioAssertRule(
                            name=edge.dependency_id[:120],
                            assert_source="body_jsonpointer",
                            target_expr=condition.pointer,
                            comparator="json_eq",
                            expected_value=condition.equals,
                        )
                    )
        if edge.kind == "data":
            if edge.binding is None:
                gap(
                    "missing_binding", "请确认响应来源和请求字段", step=end, edge=edge.dependency_id
                )
                continue
            pointer = edge.binding.from_pointer
            kind = response_type(source, pointer) if source else ""
            if source is not None and kind not in SCALAR_TYPES:
                gap(
                    "invalid_response_field",
                    "响应来源须为可定位的标量字段",
                    step=start,
                    edge=edge.dependency_id,
                    field=pointer,
                    reject=True,
                )
            variable = f"@scenario:{len(edge_ids)}"
            extracts[start].append(
                ScenarioExtractRule(
                    name=edge.dependency_id[:120],
                    source_expr=pointer,
                    var_key=variable,
                    value_type=kind,
                )
            )
            add_source(end, edge.binding.to_pointer, (variable, edge.dependency_id, kind))
    external_facts = {
        (issue.step_id, issue.constraint_id)
        for issue in unresolved
        if issue.code == BUSINESS_PRECONDITION and issue.verification_mode == "external_fact"
    }
    runtime_gaps = [
        issue
        for issue in unresolved
        if issue.code in RUNTIME_STATE_GAPS
        or (issue.code == BUSINESS_PRECONDITION and issue.verification_mode != "external_fact")
    ]
    reviewed_facts: set[tuple[str, str]] = set()
    for review in scenario.business_reviews:
        scope = (review.step_id, review.constraint_id)
        reviewed_step = steps.get(review.step_id)
        if (
            scope not in external_facts
            or reviewed_step is None
            or reviewed_step.definition_digest != review.definition_digest
            or any(
                issue.step_id == review.step_id
                and issue.constraint_id in {None, review.constraint_id}
                for issue in runtime_gaps
            )
        ):
            gap(
                "invalid_business_review",
                "复核须对应本场景、步骤定义及可人工核验的外部事实",
                step=review.step_id,
                constraint_id=review.constraint_id,
                reject=not allow_stale_reviews,
            )
        elif review.step_id in definitions_by_step:
            reviewed_facts.add(scope)
    manual_steps = {step_id for step_id in definitions_by_step if steps[step_id].source == "manual"}
    gaps.extend(
        issue
        for issue in unresolved
        if not (
            (issue.code in INTERFACE_CHOICE_GAPS and issue.step_id in manual_steps)
            or (
                issue.code == BUSINESS_PRECONDITION
                and (issue.step_id, issue.constraint_id) in reviewed_facts
            )
            or (
                issue.code in STATE_GAP_CODES
                and issue.step_id is not None
                and issue.constraint_id is not None
                and (issue.step_id, issue.constraint_id) in verified_preconditions
            )
        )
    )
    for value in scenario.inputs:
        if value.step_id not in steps:
            gap("invalid_input", "输入指向不存在的步骤", step=value.step_id, reject=True)
        else:
            add_source(value.step_id, value.to_pointer, (value.name, None, ""))

    try:
        order = list(TopologicalSorter(parents).static_order())
    except CycleError:
        gap("dependency_cycle", "场景依赖存在环", reject=True)
        order = []
    if scenario.target_step_id in steps and order:
        ancestors = {scenario.target_step_id}
        for step_id in reversed(order):
            if step_id in ancestors:
                ancestors.update(parents[step_id])
            else:
                gap("disconnected_step", "步骤尚未连接到目标", step=step_id)

    items = []
    for step_id in order:
        definition = definitions_by_step.get(step_id)
        if definition is None:
            continue
        path = definition["fullPath"]
        method = definition["method"]
        body_type = definition["bodyType"]
        if (
            not path.startswith("/")
            or path.startswith("//")
            or any(char in path for char in "\\?#")
            or "{{" in path
            or len(path) > 1024
            or method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"}
        ):
            gap("unsupported_request", "接口路径或请求方法无法编译", step=step_id)
        if body_type not in {"json", "none", "form"}:
            gap("unsupported_body", "此请求体需要明确可运行的输入定义", step=step_id, field="/body")
        expected = definition["responseStatus"]
        if not 200 <= expected < 300:
            gap("missing_success_status", "接口缺少可用的成功响应状态", step=step_id)
        fields = request_fields(definition, set(sources[step_id]))
        bindings = []
        for target, (name, edge_id, kind) in sources[step_id].items():
            target_type = fields.get(target, ("", False))[0]
            is_body = target[:1] == ("body",)
            input_types = (
                SCALAR_TYPES | {"object", "array"}
                if is_body and body_type == "json" and not edge_id
                else SCALAR_TYPES
            )
            if target_type not in input_types or (not is_body and len(target) != 2):
                gap(
                    "invalid_request_field",
                    "请求目标须为可定位的标量字段",
                    step=step_id,
                    edge=edge_id,
                    field=pointer_text(target),
                    reject=True,
                )
            elif edge_id and kind and not compatible_binding_type(kind, target_type, target):
                gap(
                    "incompatible_binding",
                    "响应字段与请求字段类型不兼容",
                    step=step_id,
                    edge=edge_id,
                    field=pointer_text(target),
                    reject=True,
                )
            else:
                bindings.append(
                    ScenarioBinding(
                        name=name,
                        target=list(target),
                        value_type=target_type,
                        external=edge_id is None,
                    )
                )
        for field, (kind, required) in fields.items():
            if required and field not in sources[step_id]:
                gap(
                    "missing_input" if kind in SCALAR_TYPES else "unsupported_input",
                    "请求必填字段缺少已确认输入",
                    step=step_id,
                    field=pointer_text(field),
                )
        items.append(
            ScenarioCollectionItem(
                step_id=step_id,
                interface_id=steps[step_id].interface_id,
                name=definition["name"],
                step=steps[step_id].model_copy(update={"position": None}),
                request=ScenarioRequest(
                    method=method,
                    url=path,
                    body_type=body_type,
                    body={} if body_type in {"json", "form"} else None,
                ),
                bindings=bindings,
                extract_rules=extracts[step_id],
                assert_rules=[
                    ScenarioAssertRule(
                        name="成功响应",
                        assert_source="status_code",
                        comparator="eq",
                        expected_value=str(expected),
                        target_expr="",
                    ),
                    *asserts[step_id],
                ],
            )
        )
    return ScenarioValidation(
        scenario_id=scenario.scenario_id,
        status="invalid" if invalid else "incomplete" if gaps else "ready",
        execution_order=order if not gaps else [],
        gaps=gaps,
    ), items if not gaps else []


def compile_graph(
    graph: DependencyGraph,
    definitions: dict[str, dict[str, Any]],
    unresolved: dict[str, list[ScenarioGap]],
    *,
    allow_stale_reviews: bool = False,
) -> tuple[GraphValidation, dict[str, list[ScenarioCollectionItem]]]:
    validation, plans = [], {}
    for scenario in graph.scenarios:
        checked, items = compile_scenario(
            scenario,
            definitions,
            unresolved.get(scenario.scenario_id, []),
            allow_stale_reviews=allow_stale_reviews,
        )
        validation.append(checked)
        plans[scenario.scenario_id] = items
    return GraphValidation(scenarios=validation), plans


def parse_input(value: str, kind: str) -> Any:
    if not value.strip():
        raise ValueError("empty input")
    if kind == "string":
        return value
    parsed = json.loads(value)
    if kind == "number" and type(parsed) in {int, float} and math.isfinite(parsed):
        return parsed
    if kind in {"integer", "boolean"} and scalar_type(parsed) == kind:
        return parsed
    if kind in {"array", "object"}:
        if isinstance(parsed, list if kind == "array" else dict):
            json.dumps(parsed, allow_nan=False)
            return parsed
    raise ValueError("invalid input type")
