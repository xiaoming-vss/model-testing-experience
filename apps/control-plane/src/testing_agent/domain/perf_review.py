"""Read-only assessment of a performance candidate against its frozen inputs."""

import json
import re
from collections import Counter
from typing import Any
from urllib.parse import parse_qs

Json = dict[str, Any]


def _scope(
    analysis: Json, plans: list[Json], cases: list[Json], stage: str
) -> tuple[set[str], set[str]]:
    selected = {sid for p in plans for sid in p["scenarioIds"]}
    associated = {
        i
        for s in analysis["scenarios"]
        if stage == "perf_scenarios" or s["id"] in selected
        for i in s["interfaceIds"]
    }
    requested = {t["interfaceId"] for c in cases for chain in c["chains"] for t in chain["steps"]}
    return associated, requested


def _coverage(
    apis: dict[str, Json], analysis: Json, design: Json, output: Json, stage: str
) -> list[Json]:
    associated, requested = _scope(
        analysis, design.get("plans", []), output.get("cases", []), stage
    )
    gaps = {g["subject"]: g for obj in (analysis, design, output) for g in obj.get("gaps", [])}
    # A grouped gap may cite several abbreviated IDs. Never attribute ambiguous prefixes.
    prefixes = Counter(key[:8] for key in apis)
    grouped = {
        part: item
        for title, item in gaps.items()
        for part in re.findall(r"(?<![\w-])[a-f0-9]{8}(?![a-f0-9])", title)
        if prefixes[part] == 1
    }
    decisions = {
        g["subject"]: g["reason"]
        for obj in (analysis, design, output)
        for g in obj.get("gaps", [])
        if g["reason"].startswith(("无需压测", "间接覆盖", "待补充"))
    }
    rows = []
    for key, api in apis.items():
        reason = gaps.get(key, grouped.get(key[:8], {})).get("reason", "")
        if key not in associated:
            reason = decisions.get(key, reason)
        status = "待补充"
        if key in requested:
            status = "直接请求"
        elif key in associated and stage != "perf_cases":
            status = "场景关联"
        elif reason.startswith(("无需压测", "间接覆盖")):
            status = reason[:4]
        elif not reason:
            reason = "已关联但用例没有对应步骤" if key in associated else "未提供逐接口取舍依据"
        rows.append(
            {
                "id": key,
                "method": api["method"],
                "path": api["fullPath"],
                "status": status,
                "reason": reason,
                "repository": api["config"].get(
                    "softwareRepositoryName", api["softwareRepositoryId"]
                ),
            }
        )
    return rows


def _shape_warnings(
    plan: Json, case: Json | None, methods: dict[str, str], goals: list[Json]
) -> list[str]:
    issues = []
    for t in plan["targets"]:
        if t["origin"] != "requirement" or t["metric"] not in {"p95_ms", "p99_ms"}:
            continue
        text = next((g["text"] for g in goals if g["id"] == t["basis"]), "")
        metric = t["metric"].split("_")[0]
        if goals and not re.search(
            rf"{metric}.{{0,24}}?(?<!\d){re.escape(str(t['value']))}\s*(?:ms|毫秒)", text, re.I
        ):
            issues.append(
                f"{metric.upper()} {t['value']} ms 缺少同口径需求依据，业务超时不能代替响应时间"
            )
    load = plan["load"]
    ratio = re.search(r"(\d+)\s*(?:VU\s*)?读\D{0,10}(\d+)\s*(?:VU\s*)?写", plan["name"], re.I)
    weights = re.search(r"(\d+)\s*[:：/]\s*(\d+)", plan["name"])
    allocations = load.get("allocations", [])
    if allocations and re.search("串行|顺序依赖|依次调用", plan["name"]):
        issues.append("混合负载的各链独立并发，无法保证跨链执行顺序")
    if (
        load["model"] in {"request_rate", "arrival_rate"}
        and "单并发" in plan["name"]
        and load["maxVUs"] > 1
    ):
        issues.append("恒定速率允许并发增加，不能保证单并发")
    if weights and len(allocations) == 2:
        a, b = map(int, weights.groups())
        if a * allocations[1]["weightPct"] != b * allocations[0]["weightPct"]:
            issues.append("方案标注比例与实际链权重不一致")
    if ratio and not allocations and ratio[1] != ratio[2]:
        issues.append("固定单链不能分配独立读写并发，请拆分业务链")
    if not case:
        return issues
    read = write = 0
    batch = re.search(r"(\d+)\s*(?:Episode|条记录|条数据|条明细)", plan["name"], re.I)
    for chain in case["chains"]:
        weight = next(
            (a["weightPct"] for a in allocations if a["scenarioId"] == chain["scenarioId"]), 100
        )
        for step in chain["steps"]:
            if methods[step["interfaceId"]] in {"GET", "HEAD", "OPTIONS"}:
                read += weight
            else:
                write += weight
            body = step["body"]
            arrays = [
                len(x)
                for x in (body.values() if isinstance(body, dict) else [body])
                if isinstance(x, list)
            ]
            if batch and arrays and max(arrays) < int(batch[1]):
                issues.append(
                    f"目标规模 {batch[1]}，请求数组最多 {max(arrays)} 项，请核对是否由预置数据提供"
                )
    if load["model"] == "vus":
        rate = re.search(r"每秒\s*(\d+)\s*次", plan["name"])
        if rate and sum(step["thinkTimeMs"] for step in case["chains"][0]["steps"]) == 0:
            issues.append("固定并发未设思考时间，实际频率取决于响应时间")
    if ratio and read * int(ratio[2]) != write * int(ratio[1]):
        issues.append("步骤与权重无法实现方案标注的读写比例")
    return issues


def _constant_credentials(value: Any) -> bool:
    if isinstance(value, list):
        return any(_constant_credentials(item) for item in value)
    if not isinstance(value, dict):
        return False
    for key, item in value.items():
        if re.fullmatch(
            r"password|access_?key(_?id)?|secret_?access_?key|api_?key|client_?secret|token",
            key,
            re.I,
        ):
            if not isinstance(item, str) or not re.fullmatch(
                r"\{\{(?:env|var|data)\.\w+\}\}", item
            ):
                return True
        if _constant_credentials(item):
            return True
    return False


def _step_checks(step: Json, config: Json) -> list[str]:
    issues = []
    headers = {k.lower(): v for k, v in step["headers"].items()}
    security = config.get("security")
    if (
        security
        and (not isinstance(security, list) or {} not in security)
        and not {"authorization", "cookie", "x-api-key"}.intersection(headers)
    ):
        issues.append("缺少鉴权，请核对安全方案与环境变量")
    if config.get("authHeader") and not re.fullmatch(
        r"Bearer \{\{env\.\w+\}\}", headers.get("authorization", ""), re.I
    ):
        issues.append("缺少 Bearer 环境变量引用")
    query = parse_qs(step["path"].partition("?")[2])
    for section, actual in (("query", query), ("headers", headers)):
        for field in config.get(section) or []:
            if not isinstance(field, dict):
                continue
            name = field.get("name", "")
            if (
                field.get("required")
                and (name.lower() if section == "headers" else name) not in actual
            ):
                issues.append(f"缺少必填 {section} 参数 {name}")
    schema = config.get("bodySchema") or {}
    body = step["body"]
    if _constant_credentials(body):
        issues.append("请求体凭据字段使用常量，需改用受控变量并核验配置")
    if config.get("bodyType") in ("json", "form", "raw") and body is None:
        issues.append("缺少请求体")
    if (
        isinstance(schema, dict)
        and isinstance(body, dict)
        and isinstance(schema.get("required"), list)
    ):
        for name in schema["required"]:
            if name not in body:
                issues.append(f"缺少请求体字段 {name}")
    if not step["checks"]:
        issues.append("仅校验状态码，请核对业务成功条件")
    return issues


def review(stage: str, src: Json, value: Json, environments: list[set[str]]) -> Json:
    apis = {a["interfaceId"]: a for a in src.get("interfaces", [])}
    methods = {k: a["method"] for k, a in apis.items()}
    analysis = src.get("analysis", value)
    design = src.get("design", value)
    cases = {c["planId"]: c for c in value.get("cases", [])}
    checks = []
    decisions: list[Json] = []
    preparation: list[Json] = []
    datasets = []
    variables: set[str] = set()
    for p in design.get("plans", []):
        case = cases.get(p["id"])
        issues = _shape_warnings(p, case, methods, src.get("goals", []))
        if stage == "perf_cases" and not case:
            issues.append("方案未生成用例")
        if case:
            for gap in value.get("gaps", []):
                if gap["subject"] == p["id"]:
                    issues.append("前置条件待核对：" + gap["reason"])
            if len(case["name"].strip()) > 120:
                issues.append("用例名称超过正式导入的 120 字限制")
            for chain in case["chains"]:
                inputs = json.dumps(
                    [{k: step[k] for k in ("body", "path", "headers")} for step in chain["steps"]]
                )
                refs = set(re.findall(r"\{\{data\.(\w+)\}\}", inputs))
                variables.update(re.findall(r"\{\{env\.(\w+)\}\}", inputs))
                columns = Counter(
                    col
                    for d in p["datasets"]
                    if d["scenarioId"] == chain["scenarioId"]
                    for col in d["columns"]
                )
                if any(columns[col] > 1 for col in refs):
                    issues.append("同链多个数据集提供同名列，需核对数据来源")
                for d in p["datasets"]:
                    if d["scenarioId"] != chain["scenarioId"]:
                        continue
                    datasets.append(p["id"] + ":" + d["key"])
                    if not refs.intersection(d["columns"]):
                        issues.append(f"数据集 {d['key']} 未被步骤引用")
                    elif unused := sorted(set(d["columns"]) - refs):
                        issues.append(
                            f"{d['key']} 未直接引用的列：{'、'.join(unused)}，请核对造数或观测用途"
                        )
                writes = False
                for step in chain["steps"]:
                    api = apis[step["interfaceId"]]
                    writes |= api["method"] not in {"GET", "HEAD", "OPTIONS"}
                    issues.extend(
                        f"{step['name']} · {msg}" for msg in _step_checks(step, api["config"])
                    )
                if writes:
                    issues.append("含写操作，需确认隔离、前置状态和清理方式")
        for issue in dict.fromkeys(issues):
            is_prep = issue.startswith(("含写操作", "前置条件待核对")) or "未直接引用的列" in issue
            (preparation if is_prep else decisions).append({"id": p["id"], "reason": issue})
        if issues:
            checks.append({"plan": p["name"], "issues": list(dict.fromkeys(issues))})
    return {
        "interfaces": _coverage(apis, analysis, design, value, stage),
        "checks": checks,
        "decisions": decisions,
        "preparation": preparation,
        "datasets": datasets,
        "variables": sorted(variables),
        "matchingEnvironments": sum(variables <= keys for keys in environments),
        "prerequisites": list(
            dict.fromkeys(x for s in analysis["scenarios"] for x in s["dataNeeds"])
        ),
    }
