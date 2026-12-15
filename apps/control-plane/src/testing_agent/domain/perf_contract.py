"""Performance candidate contract shared by the independently deployed workers and control plane."""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

STAGES = {
    "perf_scenarios": ("analysisInput", "scenarios"),
    "perf_plans": ("planInput", "plans"),
    "perf_cases": ("caseInput", "cases"),
}
Json = dict[str, Any]


@lru_cache
def validator(key: str) -> Draft202012Validator:
    schema = json.loads(Path(__file__).with_name("perf_generation.schema.json").read_text())
    return Draft202012Validator({"$defs": schema["$defs"], "$ref": "#/$defs/" + key})


def validate_shape(key: str, body: Any) -> None:
    error = next(validator(key).iter_errors(body), None)
    if error:
        raise ValueError(f"{key} 的 {error.json_path} 不符合字段约束 ({error.validator})")


def index(rows: list[Json], key: str) -> dict[str, Json]:
    values = {row[key]: row for row in rows}
    if len(values) != len(rows):
        raise ValueError(f"{key} 重复")
    return values


def _analysis(src: Json, rows: list[Json]) -> None:
    interfaces = index(src["interfaces"], "interfaceId")
    for row in rows:
        if not set(row["interfaceIds"]) <= interfaces.keys():
            raise ValueError("场景引用了未选接口")
        for evidence in row["evidence"]:
            if evidence["kind"] == "code":
                path = Path(evidence["path"])
                if (
                    evidence["pin"] not in src["pins"]
                    or path.is_absolute()
                    or ".." in path.parts
                    or evidence["startLine"] > evidence["endLine"]
                ):
                    raise ValueError("源码证据与本次仓库提交不符")
            if evidence["kind"] == "interface" and evidence["sourceRef"] not in row["interfaceIds"]:
                raise ValueError("接口证据不属于当前场景")
            if evidence["kind"] == "functional" and evidence["sourceRef"] not in {
                x.get("caseId") for x in src["functionalCases"]
            }:
                raise ValueError("功能证据来源不存在")


def _plans(src: Json, rows: list[Json], *, editing: bool) -> None:
    scenarios = index(src["analysis"]["scenarios"], "id")
    goals = index(src["goals"], "id")
    for number, item in enumerate(rows, 1):
        ids = item["scenarioIds"]
        if not set(ids) <= scenarios.keys() or len(ids) != len(set(ids)):
            raise ValueError("方案引用的场景不存在或重复")
        load = item["load"]
        if load["model"] == "mixed_arrival":
            chains = load["allocations"]
            if [c["scenarioId"] for c in chains] != ids or sum(
                c["weightPct"] for c in chains
            ) != 100:
                raise ValueError("混合业务分配需覆盖全部场景且总和为 100")
            if any(
                load["ratePerSecond"] * load["durationSec"] * c["weightPct"] % 100 for c in chains
            ):
                raise ValueError("业务启动计划不能包含小数次迭代")
        else:
            if len(ids) != 1:
                raise ValueError("独立负载仅可绑定一个场景")
            chains = [load] if "maxVUs" in load else []
        if any(c["preAllocatedVUs"] > c["maxVUs"] for c in chains):
            raise ValueError("预分配 VU 超过上限")
        stages = load.get("stages", [])
        if any(not (x["rampSec"] or x["holdSec"]) for x in stages):
            raise ValueError(f"第 {number} 份方案的阶段爬坡与保持时长不能同时为零")
        peak = (
            sum(c["maxVUs"] for c in chains) or load.get("vus") or max(s["target"] for s in stages)
        )
        if peak > src["limits"].get("maxTotalVUs", peak):
            raise ValueError("负载超出 VU 预算")
        for pointer, origin in item["origins"].items():
            if not pointer.startswith("/load") or not origin["basis"].strip():
                raise ValueError("缺少负载参数来源")
            if origin["origin"] == "user" and origin["basis"] == "manual_edit" and editing:
                continue
            if (
                origin["origin"] != "suggestion"
                and goals.get(origin["basis"], {}).get("origin") != origin["origin"]
            ):
                raise ValueError("负载来源无法追溯")
        for origin in item["targets"]:
            if (
                origin["origin"] != "suggestion"
                and goals.get(origin["basis"], {}).get("origin") != origin["origin"]
            ):
                raise ValueError("指标来源无法追溯")
        for target in item["targets"]:
            if target["scope"] != "case" and not any(
                target["scope"] in scenarios[i]["interfaceIds"] for i in ids
            ):
                raise ValueError("指标范围无效")
            if target["metric"] == "error_ratio" and target["value"] > 1:
                raise ValueError("错误率超过 1")
        for dataset in index(item["datasets"], "key").values():
            if dataset["scenarioId"] not in ids or (
                dataset["exclusive"]
                and (dataset["strategy"] in ("random", "cycle") or dataset["onExhausted"] != "fail")
            ):
                raise ValueError(
                    f"第 {number} 份方案数据集须归属本方案场景，"
                    "独占时使用 per_vu 或 unique_per_iteration 且 onExhausted=fail"
                )


def _steps(
    steps: list[Json], apis: dict[str, Json], ids: list[str], env: list[str], columns: set[str]
) -> None:
    known = {
        "uuid",
        "timestamp",
        "vu",
        "iteration",
        "env.PERF_STORAGE_ACCESS_KEY",
        "env.PERF_STORAGE_SECRET_KEY",
        *("env." + k for k in env),
        *("data." + c for c in columns),
    }
    index(steps, "name")
    for step in steps:
        key = step["interfaceId"]
        if key not in ids or key not in apis:
            raise ValueError("步骤引用了未选接口")
        path = step["path"].split("?", 1)[0]
        parts = apis[key]["fullPath"].split("/")
        actual = path.split("/")
        if (
            not path.startswith("/")
            or path.startswith("//")
            or len(parts) != len(actual)
            or any(
                a != b and not re.fullmatch(r"\{[\w-]+\}", a)
                for a, b in zip(parts, actual, strict=True)
            )
            or any(x in (".", "..", "") for x in actual[1:] if path != "/")
        ):
            raise ValueError("请求地址不匹配冻结接口")
        if (
            step["contentType"] == "none"
            and step["body"] is not None
            or step["contentType"] == "text"
            and not isinstance(step["body"], str)
        ):
            raise ValueError("请求体类型不匹配")
        for k, v in step["headers"].items():
            if k.lower() in ("authorization", "cookie", "x-api-key") and not re.fullmatch(
                r"(?:Bearer |Basic )?\{\{env\.\w+\}\}", v
            ):
                raise ValueError("鉴权头必须使用环境占位符")
        refs = re.findall(r"\{\{([^{}]+)\}\}", json.dumps(step, ensure_ascii=False))
        if not {x.strip() for x in refs} <= known:
            raise ValueError("存在未声明、跨链或尚未提取的变量")
        known.update("var." + name for name in index(step["extract"], "name"))


def validate(stage: str, src: Json, value: Json, *, editing: bool = False) -> None:
    input_key, output_key = STAGES[stage]
    validate_shape(input_key, src)
    validate_shape(output_key, value)
    rows = value[output_key]
    index(rows, "planId" if output_key == "cases" else "id")
    if not rows and not value["gaps"]:
        raise ValueError("空产物需要说明缺口")
    if output_key == "scenarios":
        _analysis(src, rows)
    elif output_key == "plans":
        _plans(src, rows, editing=editing)
    else:
        plans = index(src["design"]["plans"], "id")
        scenarios = index(src["analysis"]["scenarios"], "id")
        apis = index(src["interfaces"], "interfaceId")
        for case in rows:
            plan = plans.get(case["planId"])
            if not plan or [c["scenarioId"] for c in case["chains"]] != plan["scenarioIds"]:
                raise ValueError("业务链必须与方案一致")
            for chain in case["chains"]:
                if plan["load"]["model"] == "request_rate" and len(chain["steps"]) != 1:
                    raise ValueError("固定请求速率仅支持单步骤")
                sid = chain["scenarioId"]
                cols = {k for d in plan["datasets"] if d["scenarioId"] == sid for k in d["columns"]}
                _steps(chain["steps"], apis, scenarios[sid]["interfaceIds"], src["envNames"], cols)
        if plans.keys() - {x["planId"] for x in rows} - {x["subject"] for x in value["gaps"]}:
            raise ValueError("缺少方案对应的用例或缺口说明")
