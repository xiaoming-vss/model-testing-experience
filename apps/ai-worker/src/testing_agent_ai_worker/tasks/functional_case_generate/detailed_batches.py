"""Functional detailed case batching helpers."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from typing import Any
from uuid import uuid4

from testing_agent_ai_worker.agent import create_agent
from testing_agent_ai_worker.agent.prompt import build_skill_message
from testing_agent_ai_worker.tasks.runtime_json import strip_json_fence

from .case_ids import assign_case_ids
from .case_planning import CasePlan, plan_case_generation, planning_points
from .case_review import review_cases
from .confirmed_rules import with_decisions
from .coverage_inputs import finish_history_review
from .coverage_reconciliation import (
    Deferred,
    finish_transfers,
    reconcile,
    recover_material_gaps,
    repair_gaps,
)
from .coverage_windows import size
from .evidence_alignment import align_evidence
from .execution_groups import before_merge, share_execution
from .expectation_basis import check_expectations
from .final_repairs import repair_remaining
from .historical_proof import compatible_library, resolve_history_gaps
from .joint_coverage import reconcile_joint
from .module_execution import ModuleProgress, module_dispatch, prepare_module_workspace
from .pending_material import attach_pending, project_points, prompt_material
from .prompt_scope import material_view, prompt_json, target_chunks
from .step_evidence import build_evidence, check_steps, refine_evidence
from .target_audit import audit_targets
from .target_batches import check_new_cases, generate_targets, scoped_batch
from .validation import (
    CaseRetentionError,
    context,
    generate_validated,
    validate_traceable_points,
)

LOGGER = logging.getLogger("testing_agent_ai_worker")


def _module_of(case: Any) -> str:
    return str(case.get("case_module") or case.get("module") or "未分组").strip() or "未分组"


def _remaining_cases(previous: list[Any], output: dict[str, Any]) -> list[Any]:
    known = {case["case_id"] for case in previous if case.get("case_id")}
    removed = [item["caseId"] for item in output.get("removedCases") or []]
    declared = set(removed)
    if len(removed) != len(declared):
        raise CaseRetentionError("removedCases 中的 caseId 不得重复")
    if declared - known:
        raise CaseRetentionError("removedCases 中的 caseId 必须来自当前模块的候选用例")
    return [case for case in previous if case.get("case_id") not in declared]


def _retention_check(previous: list[Any]) -> Callable[[dict[str, Any]], None]:
    """A revision keeps every current case that it does not declare in ``removedCases``."""

    def check(output: dict[str, Any]) -> None:
        remaining = _remaining_cases(previous, output)
        cases = output["cases"]
        kept = {case["case_id"] for case in assign_case_ids(cases, remaining)}
        lost = [case for case in remaining if case.get("case_id") and case["case_id"] not in kept]
        if lost:
            listing = "、".join(
                f"{case.get('case_title') or case.get('title') or case.get('name')}"
                f"（{case['case_id']}）"
                for case in lost[:20]
            )
            raise CaseRetentionError(
                f"未保留也未声明删除的当前用例：{listing}。"
                "未涉及修改的用例必须保留；确需删除的用例请把 caseId 与原因写入 removedCases。"
            )

    return check


def _every(
    checks: list[Callable[[dict[str, Any]], None]],
) -> Callable[[dict[str, Any]], None] | None:
    """A post-validation running each applicable check; ``None`` when there is nothing to check."""

    if not checks:
        return None

    def check(output: dict[str, Any]) -> None:
        for item in checks:
            item(output)

    return check


def _build_functional_detailed_case_body(
    *,
    requirement_analysis_json: str,
    case_names_json: str,
    source_text: str = "",
) -> str:
    """为 detailed cases skill 构造固定输入骨架。"""

    return "\n\n".join(
        [
            "【需求材料】",
            source_text.strip(),
            "【测试范围风险分析 JSON】",
            requirement_analysis_json.strip(),
            "【可追溯测试点 JSON】",
            case_names_json.strip(),
        ]
    )


def _normalize_json_text(raw_json_text: str) -> str:
    """移除模型可能返回的 markdown fence，保留纯 JSON 文本。"""

    return strip_json_fence(raw_json_text)


def _build_model_batches(
    case_names_json: str, plan: CasePlan | None = None
) -> list[dict[str, Any]]:
    """按功能项拆分，保留测试点及其来源、覆盖缺口和相关审查问题。"""
    artifact = json.loads(_normalize_json_text(case_names_json))
    validate_traceable_points(artifact)
    groups: dict[str, list[dict[str, Any]]] = {}
    targets: dict[str, list[dict[str, Any]]] = {}
    if plan is None:
        for point in artifact["testPoints"]:
            groups.setdefault(point["module"], []).append(point)
    else:
        by_id = {point["id"]: point for point in artifact["testPoints"]}
        for target in plan.targets:
            module = target["module"]
            targets.setdefault(module, []).append(target)
            points = groups.setdefault(module, [])
            for ref in target["pointRefs"]:
                if ref["stage"] == "case_names":
                    point = by_id[ref["pointId"]]
                    points.append(point)
    if plan is None and not groups:
        groups["空测试点分组"] = []
    batches = []
    for module, points in groups.items():
        point_ids = {point["id"] for point in points}
        payload = {**artifact, "testPoints": points}
        # Conditions travel with the owning target, not every module.
        payload.pop("acceptanceCriteria", None)
        if "reviewIssues" in payload:
            payload["reviewIssues"] = [
                issue
                for issue in payload["reviewIssues"]
                if issue["targetType"] != "testPoint" or issue["targetId"] in point_ids
            ]
        owned = targets.get(module)
        if not owned:
            batches.append({"model_name": module, "payload": payload, "targets": owned})
            continue
        # Never split a target or its assertions between writers.
        for chunk in target_chunks(owned):
            batches.append(scoped_batch({"model_name": module, "payload": payload}, chunk))
    return batches


def _extract_cases(raw_result: str, model_name: str) -> list[Any]:
    """从单个 detailed cases 分片结果中提取 `cases` 数组。"""

    parsed_result = json.loads(_normalize_json_text(raw_result))
    if not isinstance(parsed_result, dict):
        raise ValueError(f"详细测试用例分片结果顶层必须是对象: model={model_name}")

    cases = parsed_result.get("cases")
    if not isinstance(cases, list):
        raise ValueError(f"详细测试用例分片结果 cases 必须是数组: model={model_name}")
    return cases


async def _run_detailed_case_phase(bot, prompt: str, *, session_key: str, media_args: dict) -> Any:
    """Run one program-dispatched agent without recursive model delegation."""
    started = time.monotonic()
    usage: dict = {}
    status = "failed"
    try:
        result = await bot.run(prompt, session_key=session_key, **media_args)
        usage = getattr(result, "usage", {}) or {}
        status = "completed"
        return result
    finally:
        execution = context.get()
        LOGGER.info(
            "detailed_cases_call task_id=%s run_id=%s status=%s elapsed_ms=%d subagents=%s subagent_input=%s subagent_output=%s",
            execution.task_id if execution else "",
            execution.run_id if execution else "",
            status,
            round((time.monotonic() - started) * 1000),
            usage.get("subagent_count", 0),
            usage.get("subagent_input", 0),
            usage.get("subagent_output", 0),
        )


async def run_functional_detailed_case_batches(
    *,
    requirement_analysis_json: str,
    case_names_json: str,
    session_key: str,
    skill_name: str,
    config_path: str | None = None,
    workspace: str | None = None,
    extra_instruction: str = "",
    from_config: Callable[..., Any] | None = None,
    current_cases_json: str = "",
    revision_instruction: str = "",
    source_text: str = "",
    media: list[str] | None = None,
    history_planning: dict | None = None,
) -> str:
    """执行 detailed cases 的分片生成并合并结果。"""

    factory = from_config or create_agent
    merged_cases: list[Any] = []
    plan = None
    previous_findings = None
    previous_result: dict = {}
    original_points = json.loads(_normalize_json_text(case_names_json))
    original_material = json.loads(source_text) if source_text.lstrip().startswith("{") else {}
    if original_material:
        original_material = with_decisions(original_material, json.loads(requirement_analysis_json))
        if original_material.get("effectiveDecisions"):
            source_text = json.dumps(original_material, ensure_ascii=False)
    source_text = prompt_material(source_text)
    point_set = project_points(original_points, original_material)
    if point_set is not original_points:
        case_names_json = json.dumps(point_set, ensure_ascii=False)
    criteria = point_set.get("acceptanceCriteria", [])
    revision_owners: dict[str, str] = {}
    if not revision_instruction:
        functional = planning_points(point_set)
        if history_planning is not None and "currentCases" in history_planning:

            async def review_library(prompt: str, phase: str) -> Any:
                async with factory(config_path=config_path, workspace=workspace) as agent:
                    return await agent.run(prompt, session_key=f"{session_key}:library:{phase}")

            history_planning = {
                **history_planning,
                "currentCases": await compatible_library(
                    history_planning["currentCases"],
                    original_material.get("effectiveDecisions", []),
                    review_library,
                ),
            }
        plan = await plan_case_generation(
            functional=functional,
            material=source_text,
            history=history_planning,
            factory=factory,
            config_path=config_path,
            workspace=workspace,
            session_key=session_key,
        )
    batches = _build_model_batches(case_names_json, plan)
    current_cases: list[Any] = []
    module_previous: dict[str, list[Any]] = {}
    if current_cases_json.strip() and revision_instruction:
        previous_result = json.loads(_normalize_json_text(current_cases_json))
        previous_findings = previous_result.get("historicalCaseFindings")
        current_cases = _extract_cases(current_cases_json, "当前候选结果")
        modules = {c["case_id"]: _module_of(c) for c in current_cases if c.get("case_id")}
        for row in previous_result.get("acceptanceEvidence", []):
            for link in row["evidence"]:
                if link["caseId"] in modules:
                    revision_owners.setdefault(row["id"], modules[link["caseId"]])
        # Edited candidates may contain modules absent from the original test points.
        known_modules = {batch["model_name"] for batch in batches}
        for case in current_cases:
            module = _module_of(case)
            if module not in known_modules:
                batches.append(
                    {
                        "model_name": module,
                        "payload": {
                            **batches[0]["payload"],
                            "testPoints": [],
                            "reviewIssues": [
                                issue
                                for issue in batches[0]["payload"].get("reviewIssues", [])
                                if issue["targetType"] != "testPoint"
                            ],
                        },
                    }
                )
                known_modules.add(module)
        for batch in batches:
            module_previous[batch["model_name"]] = [
                case for case in current_cases if _module_of(case) == batch["model_name"]
            ]

            batch["criteria"] = [
                row
                for row in criteria
                if not row.get("exclusionReason")
                and revision_owners.get(row["id"]) == batch["model_name"]
            ]

    material_for_generation = json.loads(source_text) if plan and original_material else None
    analysis_for_generation = (
        prompt_json(json.loads(requirement_analysis_json)) if plan else requirement_analysis_json
    )

    def prompt_for(batch: dict) -> str:
        targets = batch.get("targets")
        payload = batch["payload"]
        source = source_text
        if material_for_generation and targets:
            entries = [
                *targets,
                *payload["testPoints"],
                *payload.get("reviewIssues", []),
                *payload.get("coverageGaps", []),
            ]
            source = prompt_json(material_view(material_for_generation, entries))
        body = _build_functional_detailed_case_body(
            source_text=source,
            requirement_analysis_json=analysis_for_generation,
            case_names_json=prompt_json(payload),
        )
        if targets is not None:
            if history_planning is not None and "currentCases" in history_planning:
                body += (
                    "\n冻结材料中的确认结论优先于测试点。不要把未确认文案或截图示例当作唯一预期。"
                    "审核通过才可继续时，区分未操作与未通过，不得推断某个按钮必然存在或不存在。"
                    "失败或超时需在触发后核对状态、提示与不得流转。一次执行能连续核查的判据合并，"
                    "勿再为其中的单个观察另写用例。只生成本批未覆盖的目标，补测按 assertion 验证。"
                )
            body += "\n\n【本批生成目标】\n" + prompt_json(targets)
            if "retainedTitles" in batch:
                body += (
                    "\n本次仅补写 sourcePointId 所属的 criteria，保留 generationTargetId 原编号。"
                    "不得重写已有用例，不得引用清单外的条件。以下已保留标题仅供避重，不作为需求依据："
                    + prompt_json(batch["retainedTitles"])
                )
            if any(t.get("criteria") for t in targets):
                body += (
                    "\n执行深度：若目标描述改变数据、提交、被拒后回查或向另一入口传播，在同条用例中实际执行源操作并记录同一对象的下游证据。"
                    "前置只保留真实初态和权限，不把可执行的目标变化写成前置。比对沿用行为需取得对应基线。静态检查不凑步骤。"
                )
                body += (
                    "\n逐个核对目标的 criteria。每个 G 编号必须绑定到所属目标用例的实际步骤，写入该用例 criterionSteps 对象，值为从 1 开始的整数，指向同号操作和预期。每个条件必须可独立判断。"
                    "按条件限定的初态、事件和时点绑定。若条件明列多种失败原因，逐个沿同一对象执行到指定结果，不能以一种原因代表其他原因。"
                    "若需要对照不同事件的状态，分别提供两侧的实际触发和可比结果。写明可观察的入口，勿臆测未定义的展示位置。"
                )
        if revision_instruction:
            if batch["criteria"]:
                body += (
                    "\n【本模块验收条件 criteria】按修订后步骤重新提交 criterionSteps，不能遗漏。\n"
                    + json.dumps(batch["criteria"], ensure_ascii=False)
                )
            body += (
                "\n\n【当前模块候选用例】\n"
                + json.dumps({"cases": module_previous[batch["model_name"]]}, ensure_ascii=False)
                + "\n\n【本轮优化要求】\n"
                + revision_instruction
            )
        return build_skill_message(
            skill_name=skill_name,
            body_text=body + "\n\n【程序分派的模块】\n" + batch["model_name"],
            extra_instruction=extra_instruction,
        )

    execution = context.get()
    progress = ModuleProgress([batch["model_name"] for batch in batches], execution)
    slots = asyncio.Semaphore(2)
    dispatch = uuid4().hex
    workspaces: dict[int, str | None] = {}
    stopping = False

    async def run_module(index: int, *, initial: str | None = None) -> str:
        nonlocal stopping
        batch = batches[index]
        checks: list[Callable[[dict[str, Any]], None]] = []
        module = batch["model_name"]
        previous = module_previous.get(module, [])
        if revision_instruction:
            checks.append(_retention_check(previous))
            if criteria:

                def check_revision(out: dict) -> None:
                    check_steps(
                        [{**c, "generationTargetId": module} for c in out["cases"]],
                        {module: {g["id"] for g in batch["criteria"]}},
                    )

                checks.append(check_revision)
        elif initial is not None:
            checks.append(lambda out: check_new_cases(out, batch["targets"], module))
        async with slots:
            if stopping:
                raise asyncio.CancelledError()
            token = None
            try:
                await progress.emit(index, "running" if initial is None else "repairing")
                if index not in workspaces:
                    workspaces[index] = prepare_module_workspace(directory, index)

                async def report_validation(event: dict) -> None:
                    if event.get("status") == "repairing":
                        await progress.emit(
                            index, "repairing", repairAttempt=event["repairAttempt"]
                        )

                if execution:
                    token = context.set(replace(execution, report=report_validation))
                async with factory(config_path=config_path, workspace=workspaces[index]) as bot:

                    async def generate(prompt: str, path: str = "") -> Any:
                        if path:
                            await progress.emit(index, "repairing")
                        return await _run_detailed_case_phase(
                            bot,
                            prompt,
                            session_key=f"{session_key}:module:{dispatch}:{index}"
                            + (f":{path}" if path else ""),
                            media_args={"media": media} if media else {},
                        )

                    if initial is None and not revision_instruction:
                        result = await generate_targets(batch, index + 1, prompt_for, generate)
                    else:
                        result = await generate_validated(
                            stage="detailed_cases",
                            module=module,
                            batch=index + 1,
                            previous_cases=merged_cases if initial is not None else (),
                            initial_response=initial,
                            generate=generate,
                            inputs=prompt_for(batch),
                            post_validate=_every(checks),
                        )
                await progress.emit(
                    index, "completed", caseCount=len(_extract_cases(result, batch["model_name"]))
                )
                return result
            except asyncio.CancelledError:
                raise
            except Exception:
                stopping = True
                await progress.emit(index, "failed")
                raise
            finally:
                if token is not None:
                    context.reset(token)

    with module_dispatch(workspace, dispatch) as directory:
        await progress.emit()
        # A dense batch arriving last can otherwise leave the other slot idle.
        # Stable indices preserve progress, checkpoint identity and final merge order.
        order = list(range(len(batches)))
        if plan:
            order.sort(key=lambda i: -size(batches[i]["targets"]))
        scheduled = {index: asyncio.create_task(run_module(index)) for index in order}
        tasks = [scheduled[index] for index in range(len(batches))]
        try:
            outputs = await asyncio.gather(*tasks)
            await progress.emit(status="merging")
            reusable_cases: list[Any] = []
            for index, output in enumerate(outputs):
                # Cross-module validation remains ordered and retains bounded repair.
                from .validation import validate_output

                try:
                    validate_output("detailed_cases", output, previous_cases=merged_cases)
                except (ValueError, TypeError):
                    output = await run_module(index, initial=output)
                parsed = json.loads(output)
                module = batches[index]["model_name"]
                reusable_cases.extend(_remaining_cases(module_previous.get(module, []), parsed))
                merged_cases.extend(parsed["cases"])
            cases = assign_case_ids(merged_cases, reusable_cases)
            refs = {target["id"]: target["pointRefs"] for target in plan.targets} if plan else {}
            previous_refs = {
                case["case_id"]: case["sourcePoints"]
                for case in reusable_cases
                if case.get("case_id") and case.get("sourcePoints")
            }
            for case in cases:
                point_refs = refs.get(
                    case.get("generationTargetId") if plan else None
                ) or previous_refs.get(case["case_id"])
                if point_refs:
                    case["sourcePoints"] = point_refs
            if revision_instruction and criteria:
                by_key = {g["id"]: g for g in criteria}
                for case in cases:
                    for key in case.get("criterionSteps", {}):
                        ref = {"stage": "case_names", "pointId": by_key[key]["pointIds"][0]}
                        if ref not in case.setdefault("sourcePoints", []):
                            case["sourcePoints"].append(ref)
            issues = []
            if plan and cases:
                cases, issues = await review_cases(
                    cases=cases,
                    batches=batches,
                    material=json.loads(source_text),
                    scope=json.loads(requirement_analysis_json),
                    factory=factory,
                    config_path=config_path,
                    directory=directory,
                    session_key=session_key,
                    skill_name=skill_name,
                    progress=progress,
                    media=media,
                )
            for case in cases:
                case.pop("generationTargetId", None)
            content: dict[str, Any] = {"cases": cases}
            if issues:
                content["reviewIssues"] = issues
            if history_planning is not None or previous_findings is not None:
                content["historicalCaseFindings"] = plan.findings if plan else previous_findings

            if previous_result.get("jointChecks"):
                content["jointChecks"] = previous_result["jointChecks"]

            deferred: Deferred = []

            async def judge(text: str, index: int) -> Any:
                key = uuid4()
                folder = prepare_module_workspace(directory, key.int)
                async with factory(config_path=config_path, workspace=folder) as reviewer:
                    return await reviewer.run(
                        text, session_key=f"{session_key}:assertions:{index}:{key.hex}"
                    )

            evidence_findings = content.get("historicalCaseFindings", [])
            if plan and history_planning is not None and "currentCases" in history_planning:
                library = history_planning["currentCases"]
                material = json.loads(source_text)
                points = point_set["testPoints"]
                gaps = await reconcile(
                    cases,
                    plan.findings,
                    issues,
                    library,
                    material,
                    points,
                    judge,
                    deferred,
                    criteria=criteria,
                )
                # Extra material branches must not displace the assigned criterion owner.
                evidence_findings = [dict(f, pointRefs=list(f["pointRefs"])) for f in plan.findings]
                await repair_gaps(
                    content, gaps, library, material, points, judge, final_audit=bool(criteria)
                )
                if not issues:
                    content.pop("reviewIssues", None)
            if criteria:
                content["acceptanceEvidence"] = build_evidence(
                    criteria, cases, evidence_findings, issues
                )

                # Simple, single-owner links outside merge groups can be checked
                # alongside their final step sources in the same independent call.
                early = before_merge(content) if plan else content["acceptanceEvidence"]
                await refine_evidence(early, cases, judge)
                if plan:
                    await share_execution(content, judge)
                    await check_expectations(
                        content,
                        json.loads(source_text),
                        json.loads(requirement_analysis_json),
                        judge,
                    )
                    await align_evidence(content, judge)
            else:
                for case in cases:
                    case.pop("criterionSteps", None)
            if plan and history_planning is not None and "currentCases" in history_planning:

                async def retention_review(prompt: str, phase: str) -> Any:
                    async with factory(config_path=config_path, workspace=workspace) as agent:
                        return await agent.run(prompt, session_key=f"{session_key}:{phase}")

                await recover_material_gaps(content, json.loads(source_text), retention_review)
                finish_transfers(content, deferred)
                await resolve_history_gaps(
                    content, original_material.get("effectiveDecisions", []), retention_review
                )
                await reconcile_joint(content, history_planning["currentCases"], judge)
                await finish_history_review(content, retention_review)
            if plan and criteria:
                previous_count = len(content.get("reviewIssues", []))
                await audit_targets(content, point_set["testPoints"], judge, original_material)
                await repair_remaining(
                    content,
                    point_set["testPoints"],
                    (history_planning or {}).get("currentCases", []),
                    json.loads(source_text),
                    judge,
                    content.get("reviewIssues", [])[previous_count:],
                )
            attach_pending(content, original_material, original_points)
            counts = Counter(c["case_module"] for c in content["cases"])
            for module, batch in zip(progress.modules, batches, strict=True):
                module["caseCount"] = counts[batch["model_name"]]
            result = json.dumps(content, ensure_ascii=False)
            await progress.emit(status="completed", issueCount=len(content.get("reviewIssues", [])))
            return result
        except BaseException as error:
            stopping = True
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await progress.stop(
                "canceled" if isinstance(error, asyncio.CancelledError) else "failed"
            )
            raise
