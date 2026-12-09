"""Confirmed source validation and API provenance sidecars."""

from __future__ import annotations

from typing import Any

from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.tasks.api_case_generate.contracts import validate_extraction_object
from testing_agent_ai_worker.tasks.api_case_generate.design_contract import (
    pointer_tokens,
    validate_design_object,
)
from testing_agent_ai_worker.tasks.api_case_generate.generation_contract import flatten_design
from testing_agent_ai_worker.tasks.api_case_generate.request_schema import (
    PARAMETER_SECTIONS,
    request_schemas,
    validate_extracted_structure,
)
from testing_agent_ai_worker.tasks.api_interface_match.contracts import CONTEXT_VERSION
from testing_agent_ai_worker.tasks.api_interface_match.scope import index, parse_json
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

COVERAGE_VERSION = "api_match_design_coverage/1.0"
SOURCES_VERSION = "api_match_case_sources/1.0"
COVERAGE_FIELD = "apiMatchDesignCoverage"
CONTEXT_FIELD = "apiMatchContext"
DEFINITIONS_FIELD = "apiMatchDefinitions"

DESIGN_INSTRUCTION = (
    "逐个按已确认的动作、前置和响应证据设计可执行的单请求用例。"
    "返回 JSON 对象，字段为 apiDesign（原 Skill 的完整设计）和 apiMatchDesignCoverage。"
    "apiMatchDesignCoverage 的 schemaVersion 为 api_match_design_coverage/1.0，"
    "cases 为数组，每条与设计用例一一对应，有 designCaseId、actionIds 和 constraintIds。"
    "actionIds 至少一项，只能引用该接口绑定的动作。constraintIds 返回空数组。"
    "当前协议无法把约束 ID 绑定到可核查的设计依据，程序保留约束缺口。"
    "按本批 apiMatchRequestRequirements 区分必填和可选字段，提取描述中的必传字样不决定必填性。"
    "正向保留冻结必填字段。最小正向只移除可选字段。4xx 必填缺失用例用 remove 明确删除对应字段。"
    "路径参数始终存在，使用非法值测试路径参数。"
    "匹配来源的 data 字符串为不可拆分的 raw 正文。设计按接口实际参数覆盖，正文不参与字段补丁。"
    "每条用例独立，跨请求依赖、状态准备和顺序只作为覆盖缺口。"
)


def validate_context(context: dict, interfaces: list[dict]) -> None:
    """Reject unsupported or inconsistent confirmed sources before invoking an agent."""
    try:
        if context["schemaVersion"] != CONTEXT_VERSION or not all(
            isinstance(context[key], str) and context[key]
            for key in ("confirmationId", "scopeDigest")
        ):
            raise ValueError
        definitions = index(interfaces, "interfaceKey")
        if not definitions or definitions.keys() != context["interfaces"].keys():
            raise ValueError
        actions = _actions(context)
        index(
            [rule for action in actions.values() for rule in action["preconditions"]],
            "constraintId",
        )
        assigned = set()
        for key, row in context["interfaces"].items():
            identifier = row["interfaceId"]
            aids = _ids(row["actionIds"])
            if (
                not identifier
                or key != "if_" + identifier.encode("utf-8").hex()
                or identifier != definitions[key]["interfaceId"]
                or type(row["recordVersion"]) is not int
                or row["recordVersion"] < 1
                or not aids
                or not aids <= actions.keys()
                or assigned & aids
            ):
                raise ValueError
            assigned.update(aids)
    except (ValueError, KeyError, AttributeError, TypeError):
        raise UserFacingError("API 匹配确认快照版本或接口绑定无效") from None


def validate_matched_extraction(extraction: dict, definitions: list[dict]) -> None:
    """Use the frozen keys, endpoint identity and definition's required fields."""
    validate_extraction_object(extraction)
    if set(extraction) != {definition["interfaceKey"] for definition in definitions}:
        raise ModelContractError("提取接口键必须与冻结定义一致")
    for definition in definitions:
        endpoint = extraction[definition["interfaceKey"]]
        if endpoint["method"] != definition["method"] or endpoint["path"] != definition["fullPath"]:
            raise ModelContractError("提取方法和完整路径必须与冻结定义一致")
        schemas = request_schemas(definition)
        for section in PARAMETER_SECTIONS:
            validate_extracted_structure(
                endpoint.get(section, {}), schemas[section], headers=section == "headers"
            )
        body_type = definition["bodyType"]
        body_section = "json" if body_type == "json" else "data"
        if (
            (body_type == "none" and {"json", "data"} & endpoint.keys())
            or (body_type != "none" and body_section not in endpoint)
            or (
                body_type == "raw"
                and (
                    not isinstance(endpoint[body_section], str)
                    or endpoint[body_section] != definition["bodyText"]
                )
            )
            or (body_type in {"json", "form"} and not isinstance(endpoint[body_section], dict))
        ):
            raise ModelContractError("提取请求体类型必须与冻结定义一致")
        for schema, section in (
            (schemas.get(body_section, definition["bodySchema"]), body_section),
            (definition["responseSchema"], "response"),
        ):
            if schema is None:
                continue
            payload = endpoint.get(section)
            if payload is None:
                raise ModelContractError("提取结果遗漏冻结的请求体或响应字段")
            validate_extracted_structure(payload, schema)


def _actions(context: dict) -> dict:
    return index([action for row in context["scenarios"] for action in row["actions"]], "actionId")


def _ids(value: Any) -> set[str]:
    if (
        not isinstance(value, list)
        or any(not isinstance(item, str) or not item for item in value)
        or len(value) != len(set(value))
    ):
        raise ModelContractError("API 匹配来源标识列表无效")
    return set(value)


def context_for_interfaces(context: dict, names: list[str]) -> dict:
    interfaces = {name: context["interfaces"][name] for name in names}
    action_ids = {aid for row in interfaces.values() for aid in row["actionIds"]}
    scenarios = [
        {"scenarioId": row["scenarioId"], "title": row["title"], "actions": actions}
        for row in context["scenarios"]
        if (actions := [action for action in row["actions"] if action["actionId"] in action_ids])
    ]
    blocks = {
        source
        for row in scenarios
        for action in row["actions"]
        for source in action["sourceBlockIds"]
    }
    scenario_ids = {row["scenarioId"] for row in scenarios}
    return {
        "schemaVersion": context["schemaVersion"],
        "interfaces": interfaces,
        "scenarios": scenarios,
        "evidence": [row for row in context["evidence"] if row["sourceBlockId"] in blocks],
        "dependencies": [
            row
            for row in context.get("dependencies", [])
            if action_ids & {row["fromActionId"], row["toActionId"]}
        ],
        "coverageGaps": [
            row
            for row in context["coverageGaps"]
            if row["scenarioId"] in scenario_ids
            and (not row.get("actionId") or row["actionId"] in action_ids)
        ],
    }


def validate_design_coverage(
    value: Any, design: dict, context: dict, *, frozen: bool = False
) -> dict:
    """Verify exactly one scoped coverage row per case and derive uncovered identities."""
    if (
        not isinstance(value, dict)
        or set(value) - {"schemaVersion", "cases", "coverageGaps"}
        or value.get("schemaVersion") != COVERAGE_VERSION
        or not isinstance(value.get("cases"), list)
    ):
        raise ModelContractError("缺少受支持的 API 匹配设计覆盖")
    rows = {}
    for row in value["cases"]:
        if not isinstance(row, dict) or set(row) != {"designCaseId", "actionIds", "constraintIds"}:
            raise ModelContractError("API 匹配设计覆盖项结构无效")
        identifier = row["designCaseId"]
        if not isinstance(identifier, str) or identifier in rows:
            raise ModelContractError("设计用例来源标识无效或重复")
        rows[identifier] = row

    cases = flatten_design(design)
    if rows.keys() != {case["id"] for _, _, case in cases}:
        raise ModelContractError("设计覆盖必须逐一引用当前设计用例")
    actions = _actions(context)
    constraint_ids = {
        aid: {item["constraintId"] for item in action["preconditions"]}
        for aid, action in actions.items()
    }
    normalized = []
    covered_actions = set()
    for key, _, case in cases:
        for section, operations in case["patch"].items():
            if section in {"headers", "query", "path_params"} and any(
                len(pointer_tokens(step["path"])) != 1 for step in operations
            ):
                raise ModelContractError("确认来源的参数区补丁只允许顶层字段")
        row = rows[case["id"]]
        linked = _ids(row["actionIds"])
        constraints = _ids(row["constraintIds"])
        if (
            not linked
            or not linked <= set(context["interfaces"][key]["actionIds"])
            or not constraints <= {cid for aid in linked for cid in constraint_ids[aid]}
        ):
            raise ModelContractError("设计覆盖引用超出已确认接口的动作或约束")
        covered_actions.update(linked)
        if frozen and constraints:
            raise UserFacingError("已审核设计的约束来源缺少可核查依据，请重新生成并审核设计")
        # v1 carries IDs without a verifiable link to a request value, patch or assertion.
        normalized.append({**row, "actionIds": sorted(linked), "constraintIds": []})
    gaps = []
    for key, interface in sorted(context["interfaces"].items()):
        for aid in interface["actionIds"]:
            identity = {"interfaceKey": key, "actionId": aid}
            if aid not in covered_actions:
                gaps.append({**identity, "code": "action_not_covered"})
            gaps.extend(
                {**identity, "constraintId": cid, "code": "constraint_not_covered"}
                for cid in sorted(constraint_ids[aid])
            )
    return {"schemaVersion": COVERAGE_VERSION, "cases": normalized, "coverageGaps": gaps}


def parse_matched_design(
    raw: str, extraction: dict, context: dict, definitions: dict
) -> tuple[dict, dict]:
    value = parse_json(raw)
    if not isinstance(value, dict) or set(value) != {"apiDesign", COVERAGE_FIELD}:
        raise ModelContractError("确认来源设计必须同时返回设计和覆盖记录")
    design = validate_design_object(value["apiDesign"], extraction, definitions=definitions)
    return design, validate_design_coverage(value[COVERAGE_FIELD], design, context)


def case_sources(design: dict, coverage: dict, context: dict) -> dict:
    rows = {row["designCaseId"]: row for row in coverage["cases"]}
    return {
        "schemaVersion": SOURCES_VERSION,
        "cases": [
            {
                **rows[case["id"]],
                "caseOrderNo": order,
                "interfaceKey": key,
                "interfaceId": context["interfaces"][key]["interfaceId"],
                "recordVersion": context["interfaces"][key]["recordVersion"],
            }
            for order, (key, _, case) in enumerate(flatten_design(design), 1)
        ],
    }
