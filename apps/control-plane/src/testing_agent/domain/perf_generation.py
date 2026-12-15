"""Normalize frozen inputs and materialize performance assets without trusting model-owned IDs."""

import json
import re
from copy import deepcopy
from typing import Any

from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.domain.perf_contract import STAGES, index, validate, validate_shape

Json = dict[str, Any]


def _auth(item: Json) -> Json:
    schemes = item.get("securitySchemes") or {}
    rules = item.get("security") or []
    if not isinstance(schemes, dict) or not isinstance(rules, list) or {} in rules:
        return {}
    for rule in rules:
        if not isinstance(rule, dict) or len(rule) != 1:
            continue
        name = next(iter(rule))
        scheme = schemes.get(name)
        if (
            isinstance(scheme, dict) and str(scheme.get("scheme")).lower() == "bearer"
        ) or name.lower() in {"bearer", "bearerauth"}:
            return {"authHeader": "Bearer {{env.PERF_BEARER_TOKEN}}"}
    return {}


def _interfaces(source: Json) -> list[Json]:
    # Use library identity even when repositories expose the same verb and path.
    return [
        {
            "interfaceId": item["interfaceId"],
            "softwareRepositoryId": item["softwareRepositoryId"],
            "configKey": item["interfaceId"],
            "method": item["method"].upper(),
            "fullPath": item["fullPath"],
            "config": _auth(item)
            | {
                key: item[key]
                for key in (
                    "name",
                    "softwareRepositoryName",
                    "description",
                    "headers",
                    "pathParams",
                    "query",
                    "bodyType",
                    "bodySchema",
                    "responseStatus",
                    "responseSchema",
                    "security",
                )
                if item.get(key) is not None
            },
        }
        for item in source["perfApiSource"]["interfaces"]
    ]


def build_input(stage: str, source: Json, upstream: Json) -> Json:
    instruction = source.get("instruction", "")
    versions = {
        "perf_scenarios": "perf_analysis_input",
        "perf_plans": "perf_plan_input",
        "perf_cases": "perf_case_input",
    }
    body: Json = {"schemaVersion": versions[stage] + "/1.0", "instructions": instruction}
    body["interfaces"] = _interfaces(source)
    if stage == "perf_scenarios":
        body.update(
            material=upstream["extracting_text"],
            functionalCases=source.get("functionalCases", []),
            pins=source.get("perfPins", []),
        )
    else:
        body["analysis"] = upstream["perf_scenarios"]
        if stage == "perf_plans":
            goals = [
                {
                    "id": "material",
                    "origin": "requirement",
                    "text": json.dumps(upstream["extracting_text"], ensure_ascii=False),
                }
            ]
            if instruction:
                goals.append({"id": "user", "origin": "user", "text": instruction})
            body.update(goals=goals, limits={})
        else:
            env = sorted(
                set(re.findall(r"\{\{(?:env\.)?([a-zA-Z_]\w*)\}\}", str(body["interfaces"])))
            )
            body.update(
                design=upstream["perf_plans"], apiCases=source.get("apiCases", []), envNames=env
            )
    try:
        validate_shape(STAGES[stage][0], body)
    except ValueError as exc:
        raise dynamic_error(ErrBadRequest, str(exc)) from exc
    return body


def validate_output(stage: str, src: Json, value: Json, *, editing: bool = False) -> None:
    try:
        validate(stage, src, value, editing=editing)
    except ValueError as exc:
        raise dynamic_error(ErrBadRequest, str(exc)) from exc


def assemble_cases(src: Json, value: Json, files: dict[str, str] | None = None) -> list[Json]:
    validate_output("perf_cases", src, value)
    plans = index(src["design"]["plans"], "id")
    methods = {i["interfaceId"]: i["method"] for i in src["interfaces"]}
    results = []
    for item in deepcopy(value["cases"]):
        plan = plans[item["planId"]]
        load = deepcopy(plan["load"])
        case: Json = {
            "name": item["name"].strip(),
            "load": load,
            "acceptance": {"source": "missing", "confirmed": False},
        }
        if plan["datasets"]:
            case["data"] = []
            for dataset in plan["datasets"]:
                filename = (files or {}).get(plan["id"] + ":" + dataset["key"])
                if not filename:
                    raise dynamic_error(ErrBadRequest, "请先绑定方案所需的测试数据版本")
                case["data"].append(
                    {
                        "name": dataset["key"],
                        "source": filename,
                        "strategy": dataset["strategy"],
                        "onExhausted": dataset["onExhausted"],
                    }
                )
        for chain in item["chains"]:
            for step in chain["steps"]:
                step["method"] = methods[step.pop("interfaceId")]
        mixed = load["model"] == "mixed_arrival"
        if mixed:
            case["chains"] = [
                {
                    **chain,
                    **allocation,
                    "dataNames": [
                        d["key"] for d in plan["datasets"] if d["scenarioId"] == chain["scenarioId"]
                    ],
                }
                for chain, allocation in zip(item["chains"], load.pop("allocations"), strict=True)
            ]
        else:
            case["steps"] = item["chains"][0]["steps"]
            if load["model"] == "staged_vus":
                load["finalDown"] = str(load.pop("finalDownSec")) + "s"
                for row in load["stages"]:
                    for field in ("ramp", "hold"):
                        row[field] = str(row.pop(field + "Sec")) + "s"
            else:
                load["duration"] = str(load.pop("durationSec")) + "s"
                if "ratePerSecond" in load:
                    load["rate"] = load.pop("ratePerSecond")
                    load["timeUnit"] = "1s"
        results.append({"specVersion": "1.1" if mixed else "1.0", "case": case})
    if not results:
        raise dynamic_error(ErrBadRequest, "没有可导入的性能用例")
    return results
