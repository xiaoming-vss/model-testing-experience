"""Control-plane checks for confirmed API artifacts and their provenance."""

from typing import Any

from testing_agent.core.errors import ErrBadRequest
from testing_agent.domain.generation_content_hash import generation_content_hash
from testing_agent.services.import_payload import parse_import_payload


def validate_confirmed_extraction(value: dict[str, Any], source: dict[str, Any]) -> None:
    definitions = {item["interfaceKey"]: item for item in source["interfaces"]}
    if set(value) != set(definitions):
        raise ErrBadRequest()
    for key, definition in definitions.items():
        item = value[key]
        if (
            not isinstance(item, dict)
            or item.get("method") != definition["method"]
            or item.get("path") != definition["fullPath"]
            or set(item)
            - {"path", "method", "headers", "path_params", "query", "json", "data", "response"}
            or ("json" in item and "data" in item)
        ):
            raise ErrBadRequest()
        for name, field in (
            ("headers", "headers"),
            ("path_params", "pathParams"),
            ("query", "query"),
        ):
            fields = item.get(name, {})
            required = {
                str(param.get("name", "")).lower()
                for param in definition[field]
                if param.get("required") or name == "path_params"
            }
            if not isinstance(fields, dict) or not required <= {field.lower() for field in fields}:
                raise ErrBadRequest()
        body_type = definition["bodyType"]
        if (
            (body_type == "json" and "json" not in item)
            or (body_type in {"form", "raw"} and "data" not in item)
            or (body_type == "none" and ("json" in item or "data" in item))
        ):
            raise ErrBadRequest()
        for schema, section in (
            (definition["bodySchema"], "json" if body_type == "json" else "data"),
            (definition["responseSchema"], "response"),
        ):
            if schema is None:
                continue
            payload = item.get(section)
            if payload is None:
                raise ErrBadRequest()
            required = schema.get("required", []) if isinstance(schema, dict) else []
            if required and (not isinstance(payload, dict) or not set(required) <= payload.keys()):
                raise ErrBadRequest()


def _design_cases(design: Any, context: dict[str, Any]) -> dict[str, dict[str, Any]]:
    if not isinstance(design, dict) or not isinstance(design.get("interfaces"), dict):
        raise ErrBadRequest()
    by_key = context["interfaces"]
    if set(design["interfaces"]) != set(by_key):
        raise ErrBadRequest()
    return {
        case["id"]: {"interfaceKey": key, "case": case, "endpoint": endpoint}
        for key, endpoint in design["interfaces"].items()
        for case in endpoint["cases"]
    }


def _ids(row: dict[str, Any], key: str) -> set[str]:
    value = row.get(key)
    if (
        not isinstance(value, list)
        or any(not isinstance(item, str) or not item for item in value)
        or len(set(value)) != len(value)
    ):
        raise ErrBadRequest()
    return set(value)


def validate_design_coverage(summary: Any, design: Any, context: dict[str, Any]) -> dict[str, Any]:
    """Freeze the action and constraint identities that the design reported."""
    cases = _design_cases(design, context)
    constraints_by_action = {
        action["actionId"]: {item["constraintId"] for item in action["preconditions"]}
        for scenario in context["scenarios"]
        for action in scenario["actions"]
    }
    value = summary.get("apiMatchDesignCoverage") if isinstance(summary, dict) else None
    if (
        not isinstance(value, dict)
        or set(value) != {"schemaVersion", "cases"}
        or value["schemaVersion"] != "api_match_design_coverage/1.0"
        or not isinstance(value.get("cases"), list)
        or len(value["cases"]) != len(cases)
    ):
        raise ErrBadRequest()
    normalized = {}
    for row in value["cases"]:
        if not isinstance(row, dict) or set(row) != {"designCaseId", "actionIds", "constraintIds"}:
            raise ErrBadRequest()
        case_id = row["designCaseId"]
        if not isinstance(case_id, str) or case_id not in cases or case_id in normalized:
            raise ErrBadRequest()
        interface = context["interfaces"][cases[case_id]["interfaceKey"]]
        actions = _ids(row, "actionIds")
        constraints = _ids(row, "constraintIds")
        if (
            not actions
            or not actions <= set(interface["actionIds"])
            or not constraints
            <= {constraint for action in actions for constraint in constraints_by_action[action]}
        ):
            raise ErrBadRequest()
        normalized[case_id] = {
            **row,
            "actionIds": sorted(actions),
            "constraintIds": sorted(constraints),
        }
    return {"schemaVersion": value["schemaVersion"], "cases": list(normalized.values())}


def _design_url(endpoint: dict[str, Any], case: dict[str, Any]) -> str:
    path = endpoint["path"]
    patch = case.get("patch", {})
    if not isinstance(patch, dict) or not isinstance(patch.get("path_params", []), list):
        raise ErrBadRequest()
    for step in patch.get("path_params", []):
        pointer = step.get("path") if isinstance(step, dict) else None
        if not isinstance(pointer, str) or not pointer.startswith("/") or "/" in pointer[1:]:
            raise ErrBadRequest()
        parameter = pointer[1:].replace("~1", "/").replace("~0", "~")
        if step.get("op") in {"add", "replace"}:
            path = path.replace("{" + parameter + "}", str(step.get("value")))
    return path


def validate_generated_sources(
    summary: Any, content: str, source: dict[str, Any], config: dict[str, Any]
) -> dict[str, Any]:
    """Bind each single-request YAML row to the exact frozen design case."""
    context = source["apiMatchContext"]
    cases = _design_cases(config.get("apiDesign"), context)
    coverage = validate_design_coverage(
        {"apiMatchDesignCoverage": config.get("apiMatchDesignCoverage")},
        config.get("apiDesign"),
        context,
    )
    coverage_by_id = {item["designCaseId"]: item for item in coverage["cases"]}
    value = summary.get("apiMatchCaseSources") if isinstance(summary, dict) else None
    payload = parse_import_payload(content)
    rows = payload.get("cases")
    if (
        not isinstance(value, dict)
        or set(value) != {"schemaVersion", "cases"}
        or value["schemaVersion"] != "api_match_case_sources/1.0"
        or not isinstance(value.get("cases"), list)
        or not isinstance(rows, list)
        or len(value["cases"]) != len(cases)
        or len(rows) != len(cases)
    ):
        raise ErrBadRequest()
    normalized = []
    for order, (entry, row, (case_id, design)) in enumerate(
        zip(value["cases"], rows, cases.items(), strict=True), start=1
    ):
        interface_key = design["interfaceKey"]
        interface = context["interfaces"][interface_key]
        expected = {
            **coverage_by_id[case_id],
            "caseOrderNo": order,
            "interfaceKey": interface_key,
            "interfaceId": interface["interfaceId"],
            "recordVersion": interface["recordVersion"],
        }
        if (
            not isinstance(entry, dict)
            or set(entry) != set(expected)
            or _ids(entry, "actionIds") != set(expected["actionIds"])
            or _ids(entry, "constraintIds") != set(expected["constraintIds"])
            or any(
                entry[key] != expected[key]
                for key in expected.keys() - {"actionIds", "constraintIds"}
            )
            or row.get("orderNo") != order
            or row.get("name") != design["case"]["title"]
            or row.get("method") != design["endpoint"]["method"]
            or row.get("urlTemplate") != _design_url(design["endpoint"], design["case"])
            or row.get("description", "") != design["case"].get("intent", "")
            or row.get("extractRules")
        ):
            raise ErrBadRequest()
        normalized.append({**expected, "name": row["name"]})
    return {
        "schemaVersion": value["schemaVersion"],
        "contentHash": generation_content_hash(content, "yaml"),
        "confirmationId": context["confirmationId"],
        "scopeDigest": context["scopeDigest"],
        "cases": normalized,
    }
