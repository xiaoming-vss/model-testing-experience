"""Match frozen functional targets before ordinary module generation."""

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from testing_agent_ai_worker.agent.prompt import build_skill_message
from testing_agent_ai_worker.historical_test_case_artifacts import (
    validate_verification_run_input,
    validate_verification_run_output,
)
from testing_agent_ai_worker.skill_names import CASE_PLANNING_SKILL
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .batch_recovery import halves, run_partitioned
from .candidate_order import candidate_ranker
from .coverage_inputs import (
    library_findings,
    planning_module,
    review_retention,
    split_supplements,
    verify_matches,
)
from .prompt_scope import planning_view, prompt_json
from .review_batches import review_batches
from .step_evidence import check_steps, target_criteria
from .validation import OutputValidationError, generate_validated, validate_traceable_points

MAX_MERGED_CRITERIA = 24


@dataclass(frozen=True)
class CasePlan:
    targets: list[dict[str, Any]]
    findings: list[dict[str, Any]]


def target_check(targets: list[dict[str, Any]], module: str) -> Callable[[dict[str, Any]], None]:
    """A planned batch covers exactly its targets, each case filed under its target and module."""

    def check(output: dict[str, Any]) -> None:
        expected = {target["id"] for target in targets}
        actual = {case.get("generationTargetId") for case in output["cases"]}
        if actual != expected or any(case["case_module"] != module for case in output["cases"]):
            raise ModelContractError(
                f"用例与本模块待生成目标不一致，须覆盖全部目标并使用清单 ID。模块须为{module}，缺少{sorted(expected - actual)}，多余{sorted(map(str, actual - expected))}"
            )
        check_steps(output["cases"], target_criteria(targets))

    return check


def _history_inputs(history: dict) -> tuple[list[dict], list[dict]]:
    frozen = validate_verification_run_input(history["input"])
    verification = validate_verification_run_output(history["verification"], frozen)
    drafts = {item["caseId"]: item for item in verification.get("drafts", [])}
    points = []
    findings = []
    for batch, output in zip(frozen["batches"], verification["batches"], strict=True):
        impact = batch["impact"]
        reference = {"impactId": impact["impactId"], "batchId": batch["batchId"]}
        effective = {}
        for round_name in ("firstPass", "fullCasePass"):
            result = output[round_name]
            if result is None:
                continue
            effective.update((finding["caseId"], finding) for finding in result["caseFindings"])
            for point in result.get("supplementalPoints", result.get("supplementalScenarios", [])):
                title = point.get("title")
                if title is None:
                    conditions = "；".join(point["preconditions"])
                    title = f"{conditions}。{point['action']} → {point['expected']}".lstrip("。")
                points.append(
                    {
                        "module": None,
                        "title": title,
                        "impact": impact,
                        "ref": {
                            **reference,
                            "stage": "historical_test_case_verification",
                            "round": round_name,
                            "pointId": point.get("pointId") or point["scenarioId"],
                        },
                    }
                )
        for item in effective.values():
            if item["decision"] in {"reuse", "modify", "invalidate"}:
                findings.append(
                    {
                        **item,
                        **reference,
                        "id": f"F{len(findings) + 1}",
                        "impact": impact,
                        "case": frozen["fullCases"][item["caseId"]],
                        **(
                            {"original": frozen["fullCases"][item["caseId"]]}
                            if "drafts" in verification
                            else {}
                        ),
                        **({"draft": drafts[item["caseId"]]} if item["caseId"] in drafts else {}),
                    }
                )
    return points, findings


def _point_refs(sources: list[dict]) -> list[dict]:
    return [ref for point in sources for ref in (point["ref"], *point.get("also", []))]


def _target(key: str, module: str, title: str, sources: list[dict], criteria: list[dict]) -> dict:
    return {
        "id": key,
        "module": module,
        "title": title,
        **({"criteria": criteria} if criteria else {}),
        "pointRefs": _point_refs(sources),
        "ruleImpacts": [point["impact"] for point in sources if "impact" in point],
    }


def _materialize_plan(
    groups: list[dict], points: dict[str, dict], findings: dict[str, dict]
) -> CasePlan:
    targets = []
    seen = set()
    history = {
        key: {
            **{
                field: value
                for field, value in item.items()
                if field not in {"id", "case", "impact"}
            },
            **({"rule": item["impact"]} if "impact" in item and "original" in item else {}),
            "title": item["case"]["title"],
            "pointRefs": [],
        }
        for key, item in findings.items()
    }
    invalidated = {item["caseId"] for item in history.values() if item["decision"] == "invalidate"}
    for group in groups:
        ids = group["pointIds"]
        if (
            any(point_id not in points for point_id in ids)
            or seen.intersection(ids)
            or len(set(ids)) != len(ids)
        ):
            raise ModelContractError("生成规划包含未知或重复的测试点")
        seen.update(ids)
        sources = [points[point_id] for point_id in ids]
        primary = sources[0]
        if "impact" in primary and any("impact" not in point for point in sources):
            raise ModelContractError("功能测试点必须优先作为合并代表")
        module = planning_module(primary, group)
        finding_id = group["findingId"]
        if finding_id is not None:
            finding = history.get(finding_id)
            if (
                finding is None
                or finding["decision"] not in {"reuse", "modify"}
                or finding["caseId"] in invalidated
            ):
                raise ModelContractError("生成规划只能匹配已有的可复用或需修改结论")
            finding["pointRefs"].extend(_point_refs(sources))
            continue
        criteria = [g for point in sources for g in point.get("criteria", [])]
        title = primary["title"]
        owner = group.get("partialOwner")
        if owner:
            history[owner]["pointRefs"].extend(_point_refs(sources))
            criteria = [criteria[i] for i in group["remaining"]]
            title = "旧用例已覆盖主目标，仅生成以下未覆盖条件的完整可执行路径：" + "；".join(
                " / ".join(g[f] for f in ("context", "action", "expected")) for g in criteria
            )
        if len(ids) > 1 and len(criteria) > MAX_MERGED_CRITERIA and not owner:
            # The planner's representative is not the owner of every condition.
            # Restore source identities only after all reuse decisions are settled.
            for pid, source in zip(ids, sources, strict=True):
                targets.append(
                    _target(
                        pid,
                        source["module"] or module,
                        source["title"],
                        [source],
                        source.get("criteria", []),
                    )
                )
        else:
            targets.append(_target(ids[0], module, title, sources, criteria))
    if seen != points.keys():
        raise ModelContractError("生成规划遗漏测试点")
    return CasePlan(
        targets, [f for f in history.values() if f.get("origin") != "current" or f["pointRefs"]]
    )


def _planning_finding(finding: dict) -> dict:
    """Match the operative steps, retaining the original only as change context."""
    row = {k: v for k, v in finding.items() if k not in {"original", "draft"}}
    if "draft" in finding:
        row.update(case=finding["draft"], original=finding["original"])
    return row


def planning_points(artifact: dict) -> list[dict]:
    """Reject unowned requirements before spending any model calls on the library."""
    validate_traceable_points(artifact)
    assigned: dict[str, list[dict]] = {}
    missing = []
    for item in artifact.get("acceptanceCriteria", []):
        if "exclusionReason" in item:
            continue
        if not item["pointIds"]:
            blocks = "、".join(item["materialBlockIds"][:3])
            missing.append(f"{item['id']}（材料 {blocks}）")
            continue
        assigned.setdefault(item["pointIds"][0], []).append(item)
    if missing:
        raise OutputValidationError(
            f"有未覆盖的验收条件，请先补充测试点（共 {len(missing)} 项）："
            + "、".join(missing[:10])
        )
    return [
        {
            "module": point["module"],
            "title": point["name"],
            **({"criteria": assigned[point["id"]]} if point["id"] in assigned else {}),
            "ref": {"stage": "case_names", "pointId": point["id"]},
            **(
                {"confirmedCriteria": point["confirmedCriteria"]}
                if "confirmedCriteria" in point
                else {}
            ),
        }
        for point in artifact["testPoints"]
    ]


async def plan_case_generation(
    *,
    functional: list[dict],
    material: str,
    history: dict | None,
    factory,
    config_path: str | None,
    workspace: str | None,
    session_key: str,
) -> CasePlan:
    """Return checked module targets and the original historical conclusions."""
    enhanced = history is not None and "currentCases" in history
    supplemental, historical_findings = (
        _history_inputs(history)
        if history is not None and (not enhanced or "verification" in history)
        else ([], [])
    )

    async def review(prompt: str, phase: str) -> Any:
        async with factory(config_path=config_path, workspace=workspace) as agent:
            return await agent.run(prompt, session_key=f"{session_key}:planning:{phase}")

    if enhanced and history is not None:
        frozen = history.get("input", {})
        if isinstance(frozen, str):
            frozen = json.loads(frozen)
        await review_retention(
            historical_findings, frozen.get("reviewContext", {}).get("confirmedItems", {}), review
        )
        supplemental = await split_supplements(functional, supplemental, review)
        historical_findings.extend(library_findings(history["currentCases"]))
    points = {
        f"P{index}": point for index, point in enumerate([*functional, *supplemental], start=1)
    }
    findings = {item["id"]: item for item in historical_findings}
    library = {k: f["original"] for k, f in findings.items() if f.get("origin") == "current"}
    rank = candidate_ranker(library)
    payload = {
        "material": json.loads(material),
        "points": [
            {
                "id": key,
                "source": "historical" if "impact" in point else "functional",
                **({"preferred": rank(point["title"])[:3]} if library else {}),
                **{field: value for field, value in point.items() if field != "ref"},
            }
            for key, point in points.items()
        ],
        "findings": [
            (
                {"id": f["id"], "decision": f["decision"], "case": f.get("draft", f["case"])}
                if enhanced
                else _planning_finding(f)
            )
            for f in historical_findings
            if f["decision"] in ("modify", "reuse")
        ],
    }
    if not points:
        return _materialize_plan([], points, findings)

    async def plan_part(rows: list[dict], position: str) -> list[dict]:
        subset = {p["id"]: points[p["id"]] for p in rows}

        def validate_plan(output: dict) -> None:
            _materialize_plan(output["groups"], subset, findings)

        local = planning_view(payload, rows) if enhanced else {**payload, "points": rows}
        async with factory(config_path=config_path, workspace=workspace) as bot:
            raw = await generate_validated(
                stage="case_planning",
                inputs=build_skill_message(
                    skill_name=CASE_PLANNING_SKILL,
                    body_text=prompt_json(local),
                    extra_instruction="含功能点时将代表功能点放在 pointIds 首位，平台自动沿用该点的冻结模块，module 可省略或填 null。"
                    "只有无冻结模块的纯历史补测组需要根据材料或规则影响填写非空 module。"
                    + (
                        "libraryIndex 若存在只列本批之外的正式库候选。索引可提名给后续独立复核，不能证明覆盖、合并目标或免除生成。用 findingId 提名，勿将标题当作步骤。相同目标有正文可核实时优先核实正文。"
                        "preferred 是按实际动作与预期排序的优先检查顺序，不能代替证据核实。多条完整等效时按此顺序选择。优先复用当前需求正式用例（L 编号），再核对历史原文及修改草稿（F 编号）。"
                        "修改项 case 即生效草稿。仅条件、业务动作和所有预期完整覆盖才能绑定。"
                        "also 内的补测断言已附属到功能点，不另行派发。按实际目标匹配，不要求标题或模块相同。"
                        "可将不同点绑定到同一用例。跨组比对所有完整等价路径，避免多次生成同一行为。"
                        if enhanced
                        else "对带 original 的 modify，case 是修改草稿，original 是旧版对照。必须按 case 的前提、步骤和预期核对覆盖。"
                        "仅草稿覆盖整组所有断言时才绑定；部分覆盖或缺失的目标仍需新增。"
                        if any("draft" in f for f in historical_findings)
                        else ""
                    ),
                ),
                generate=lambda prompt: bot.run(
                    prompt, session_key=f"{session_key}:{position}:case_planning"
                ),
                post_validate=validate_plan,
            )
        return json.loads(raw)["groups"]

    async def plan_chunk(start: int) -> list[dict]:
        parts = await run_partitioned(
            payload["points"][start : start + 48],
            stage="case_planning",
            identity=[start, payload["material"], payload["findings"]],
            run=lambda rows, path: plan_part(rows, f"{start}.{path}" if path else str(start)),
            divide=halves,
        )
        return [group for part in parts for group in part]

    chunks = await review_batches(range(0, len(points), 48), plan_chunk)
    groups = [g for group in chunks for g in group]
    _materialize_plan(groups, points, findings)
    if enhanced:
        groups = await verify_matches(
            groups, points, findings, review, payload["material"].get("effectiveDecisions", [])
        )
    return _materialize_plan(groups, points, findings)
