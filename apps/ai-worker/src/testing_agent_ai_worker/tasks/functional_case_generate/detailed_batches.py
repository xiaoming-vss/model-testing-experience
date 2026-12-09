"""Functional detailed case batching helpers."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import replace
from typing import Any
from uuid import uuid4

from testing_agent_ai_worker.agent import create_agent
from testing_agent_ai_worker.agent.prompt import build_skill_message
from testing_agent_ai_worker.tasks.runtime_json import strip_json_fence
from testing_agent_ai_worker.traceable_test_points import validate_traceable_test_points

from .case_ids import assign_case_ids
from .case_planning import CasePlan, plan_case_generation
from .module_execution import ModuleProgress, module_dispatch, prepare_module_workspace
from .validation import CaseRetentionError, context, generate_validated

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


def _disallow_removals(output: dict[str, Any]) -> None:
    if output.get("removedCases"):
        raise CaseRetentionError("仅当前候选的优化任务允许声明 removedCases")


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


def _target_check(targets: list[dict[str, Any]], module: str) -> Callable[[dict[str, Any]], None]:
    """A planned batch covers exactly its targets, each case filed under its target and module."""

    def check(output: dict[str, Any]) -> None:
        expected = {target["id"] for target in targets}
        actual = {case.get("generationTargetId") for case in output["cases"]}
        if actual != expected or any(case["case_module"] != module for case in output["cases"]):
            raise ValueError("用例与本模块待生成目标不一致，须覆盖全部目标并使用清单 ID")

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
    validate_traceable_test_points(artifact)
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
            for index, ref in enumerate(target["pointRefs"]):
                if ref["stage"] == "case_names":
                    point = by_id[ref["pointId"]]
                    if index == 0 or "confirmedCriteria" in point:
                        points.append(point)
    if plan is None and not groups:
        groups["空测试点分组"] = []
    batches = []
    for module, points in groups.items():
        point_ids = {point["id"] for point in points}
        payload = {**artifact, "testPoints": points}
        if "reviewIssues" in payload:
            payload["reviewIssues"] = [
                issue
                for issue in payload["reviewIssues"]
                if issue["targetType"] != "testPoint" or issue["targetId"] in point_ids
            ]
        batches.append({"model_name": module, "payload": payload, "targets": targets.get(module)})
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
    on_progress: Callable[[str, str, int, int], None] | None = None,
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
    if history_planning is not None:
        plan = await plan_case_generation(
            case_names_json=case_names_json,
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

    prompts: list[str] = []
    for batch in batches:
        body = _build_functional_detailed_case_body(
            source_text=source_text,
            requirement_analysis_json=requirement_analysis_json,
            case_names_json=json.dumps(batch["payload"], ensure_ascii=False),
        )
        targets = batch.get("targets")
        if targets is not None:
            body += "\n\n【本批生成目标】\n" + json.dumps(targets, ensure_ascii=False)
        if revision_instruction:
            body += (
                "\n\n【当前模块候选用例】\n"
                + json.dumps({"cases": module_previous[batch["model_name"]]}, ensure_ascii=False)
                + "\n\n【本轮优化要求】\n"
                + revision_instruction
            )
        prompts.append(
            build_skill_message(
                skill_name=skill_name,
                body_text=body + "\n\n【程序分派的模块】\n" + batch["model_name"],
                extra_instruction=extra_instruction,
            )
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
        else:
            checks.append(_disallow_removals)
        targets = batch.get("targets")
        if targets is not None:
            checks.append(_target_check(targets, batch["model_name"]))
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
                    result = await generate_validated(
                        stage="detailed_cases",
                        module=batch["model_name"],
                        batch=index + 1,
                        previous_cases=merged_cases if initial is not None else (),
                        initial_response=initial,
                        generate=lambda prompt: _run_detailed_case_phase(
                            bot,
                            prompt,
                            session_key=f"{session_key}:module:{dispatch}:{index}",
                            media_args={"media": media} if media else {},
                        ),
                        inputs=prompts[index],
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
        tasks = [asyncio.create_task(run_module(index)) for index in range(len(batches))]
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
                if on_progress is not None:
                    await asyncio.to_thread(
                        on_progress, "", batches[index]["model_name"], index + 1, len(batches)
                    )
            cases = assign_case_ids(merged_cases, reusable_cases)
            refs = {target["id"]: target["pointRefs"] for target in plan.targets} if plan else {}
            previous_refs = {
                case["case_id"]: case["sourcePoints"]
                for case in reusable_cases
                if case.get("case_id") and case.get("sourcePoints")
            }
            for case in cases:
                point_refs = refs.get(case.pop("generationTargetId", None)) or previous_refs.get(
                    case["case_id"]
                )
                if point_refs:
                    case["sourcePoints"] = point_refs
            content: dict[str, Any] = {"cases": cases}
            if plan is not None or previous_findings is not None:
                content["historicalCaseFindings"] = plan.findings if plan else previous_findings
            result = json.dumps(content, ensure_ascii=False)
            await progress.emit(status="completed")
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
