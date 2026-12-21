"""Functional detailed case batching helpers."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import Counter
from collections.abc import Callable
from contextlib import AsyncExitStack
from copy import deepcopy
from dataclasses import replace
from typing import Any
from uuid import uuid4

from testing_agent_ai_worker.agent import create_agent
from testing_agent_ai_worker.agent.prompt import build_skill_message, distinct_instruction
from testing_agent_ai_worker.core.errors import AgentOutputError
from testing_agent_ai_worker.tasks.runtime_json import strip_json_fence

from .case_ids import assign_case_ids
from .case_planning import CasePlan, assigned_points, plan_case_generation, planning_points
from .case_review import ModuleReviews, recheck_revision, review_cases
from .confirmed_rules import with_decisions
from .coverage_inputs import finish_history_review
from .historical_proof import compatible_library
from .module_execution import (
    ModuleProgress,
    module_dispatch,
    prepare_module_workspace,
    report_preparation,
)
from .pending_material import attach_pending, generation_material
from .point_disputes import PointDisputes, RecheckPoints, ReviewDispute
from .prompt_scope import local_context, prompt_json, size, target_chunks
from .review_batches import review_pool
from .step_evidence import build_evidence, check_steps
from .target_batches import check_new_cases, generate_targets, scoped_batch
from .validation import (
    CaseRetentionError,
    ClarificationRequired,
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
    review_draft: dict | None = None,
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
        original_material = with_decisions(original_material)
        prompt_input = generation_material(original_material)
        if prompt_input is not original_material or original_material.get("effectiveDecisions"):
            source_text = json.dumps(prompt_input, ensure_ascii=False)
    point_set = original_points
    criteria = point_set.get("acceptanceCriteria", [])
    revision_owners: dict[str, set[str]] = {}
    removed: dict[str, str] = {}
    execution = context.get()
    saved = execution.review_draft if execution and execution.review_draft else review_draft
    if saved and not revision_instruction:
        plan = CasePlan(saved["targets"], saved["findings"])
        if execution:
            for item in saved["pendingTestPoints"]:
                execution.pending_points.setdefault(item["pointId"], item)
    elif not revision_instruction:
        functional = planning_points(point_set)
        # A frozen current library alone is not a request for historical reuse.
        # Keep the empty-list contract for coverage checks and platform validation.
        points_only = (
            history_planning is not None
            and "currentCases" in history_planning
            and "verification" not in history_planning
        )
        if points_only:
            plan = assigned_points(functional)
        elif history_planning is not None and "currentCases" in history_planning:

            async def review_library(prompt: str, phase: str) -> Any:
                async with factory(config_path=config_path, workspace=workspace) as agent:
                    return await agent.run(prompt, session_key=f"{session_key}:library:{phase}")

            if original_material.get("effectiveDecisions") and history_planning["currentCases"]:
                await asyncio.to_thread(report_preparation, "library")
            history_planning = {
                **history_planning,
                "currentCases": await compatible_library(
                    history_planning["currentCases"],
                    original_material.get("effectiveDecisions", []),
                    review_library,
                ),
            }
        await asyncio.to_thread(report_preparation, "planning")
        if plan is None:
            plan = await plan_case_generation(
                functional=functional,
                material=source_text,
                history=history_planning,
                factory=factory,
                config_path=config_path,
                workspace=workspace,
                session_key=session_key,
            )
    if execution and execution.checkpoint:
        execution.checkpoint.preparing = False
    batches = _build_model_batches(case_names_json, plan)
    disputes = PointDisputes(original_points, execution.pending_points if execution else {})
    can_defer = bool(plan and execution and execution.checkpoint and not plan.findings)
    if can_defer and disputes.pending:
        batches = [disputes.narrow(batch) for batch in batches]
    current_cases: list[Any] = []
    module_previous: dict[str, list[Any]] = {}
    if current_cases_json.strip() and revision_instruction:
        previous_result = json.loads(_normalize_json_text(current_cases_json))
        previous_findings = previous_result.get("historicalCaseFindings")
        current_cases = _extract_cases(current_cases_json, "当前候选结果")
        for item in previous_result.get("pendingTestPoints", []):
            disputes.pending[item["pointId"]] = item
        if disputes.pending:
            criteria = disputes.active(point_set)["acceptanceCriteria"]
        modules = {c["case_id"]: _module_of(c) for c in current_cases if c.get("case_id")}
        previous_evidence = {
            row["id"]: row for row in previous_result.get("acceptanceEvidence", [])
        }
        criteria = [
            dict(g, exclusionReason=previous_evidence[g["id"]]["exclusionReason"])
            if previous_evidence.get(g["id"], {}).get("status") == "excluded"
            else g
            for g in criteria
        ]
        for row in previous_evidence.values():
            for link in row["evidence"]:
                if link["caseId"] in modules:
                    revision_owners.setdefault(row["id"], set()).add(link["caseId"])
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
                and any(
                    modules[cid] == batch["model_name"]
                    for cid in revision_owners.get(row["id"], set())
                )
            ]

    material_for_generation = json.loads(source_text) if plan and original_material else None
    scope = json.loads(requirement_analysis_json) if plan else {}
    analysis_for_generation = prompt_json(scope) if plan else requirement_analysis_json
    if plan and material_for_generation:
        _, _, unresolved = local_context(material_for_generation, scope, point_set["testPoints"])
        LOGGER.info(
            "functional_review_preflight task_id=%s run_id=%s points=%d linked_questions=%d",
            execution.task_id if execution else "",
            execution.run_id if execution else "",
            len(point_set["testPoints"]),
            len(unresolved),
        )

    def prompt_for(batch: dict) -> str:
        targets = batch.get("targets")
        payload = batch["payload"]
        source = source_text
        analysis = analysis_for_generation
        questions = []
        if material_for_generation and targets:
            entries = [
                *targets,
                *payload["testPoints"],
                *payload.get("reviewIssues", []),
                *payload.get("coverageGaps", []),
            ]
            local, projected, questions = local_context(material_for_generation, scope, entries)
            source = prompt_json(local)
            analysis = prompt_json(projected)
        body = _build_functional_detailed_case_body(
            source_text=source,
            requirement_analysis_json=analysis,
            case_names_json=prompt_json(payload),
        )
        if questions:
            body += "\n【未决规则】\n" + prompt_json(questions)
        if targets is not None:
            body += "\n\n【本批生成目标】\n" + prompt_json(targets)
            if "retainedTitles" in batch:
                body += "\n【已保留标题】\n" + prompt_json(batch["retainedTitles"])
        if revision_instruction:
            if batch["criteria"]:
                body += "\n【本模块验收条件 criteria】\n" + prompt_json(batch["criteria"])
            body += (
                "\n\n【当前模块候选用例】\n"
                + json.dumps({"cases": module_previous[batch["model_name"]]}, ensure_ascii=False)
                + "\n\n【本轮优化要求】\n"
                + revision_instruction
            )
        return build_skill_message(
            skill_name=skill_name,
            body_text=body + "\n\n【程序分派的模块】\n" + batch["model_name"],
            extra_instruction=distinct_instruction(extra_instruction, revision_instruction),
        )

    progress = ModuleProgress([batch["model_name"] for batch in batches], execution)
    slots = asyncio.Semaphore(progress.concurrency)
    dispatch = uuid4().hex
    workspaces: dict[int, str | None] = {}
    stopping = False

    interrupted: AgentOutputError | TimeoutError | ConnectionError | None = None

    restored = saved["cases"] if saved else []
    frozen = {t["id"]: t for t in saved["activeTargets"]} if saved else {}

    def remember_draft(rows: list[dict], *, partial: bool) -> None:
        if not execution or not execution.checkpoint or not plan or not rows:
            return
        completed = {c["generationTargetId"] for c in rows}
        execution.review_draft = deepcopy(
            {
                "version": 1,
                "partial": partial,
                "cases": rows,
                "targets": plan.targets,
                "activeTargets": [t for b in batches for t in b["targets"] if t["id"] in completed],
                "findings": plan.findings,
                "pendingTestPoints": list(disputes.pending.values()),
                "effectiveDecisions": original_material.get("effectiveDecisions", []),
            }
        )

    async def run_module(index: int, *, initial: str | None = None) -> str:
        nonlocal stopping, interrupted
        batch = batches[index]
        checks: list[Callable[[dict[str, Any]], None]] = []
        module = batch["model_name"]
        kept: set[str] = set()
        if saved and initial is None:
            # A disputed source may invalidate one combined target, never its siblings.
            kept = {t["id"] for t in batch["targets"] if t == frozen.get(t["id"])}
            rows = [
                {k: v for k, v in row.items() if k not in {"case_id", "sourcePoints"}}
                for row in restored
                if row["generationTargetId"] in kept
            ]
            remaining = [t for t in batch["targets"] if t["id"] not in kept]
            if not remaining:
                if batch["targets"]:
                    check_new_cases({"cases": rows}, batch["targets"], module)
                await progress.emit(index, "completed", caseCount=len(rows))
                return json.dumps({"cases": rows}, ensure_ascii=False)
        else:
            rows = []
            remaining = batch.get("targets") or []
        previous = module_previous.get(module, [])
        if revision_instruction:
            checks.append(_retention_check(previous))
            if criteria:

                def check_revision(out: dict) -> None:
                    deleted = {item["caseId"] for item in out.get("removedCases") or []}
                    kept = {c["case_id"] for c in previous if c.get("case_id")} - deleted
                    required = {
                        g["id"] for g in batch["criteria"] if revision_owners[g["id"]] & kept
                    }
                    check_steps(
                        [{**c, "generationTargetId": module} for c in out["cases"]],
                        {module: required},
                    )

                checks.append(check_revision)
        elif initial is not None:
            checks.append(lambda out: check_new_cases(out, batch["targets"], module))
        async with slots:
            if stopping:
                if interrupted:
                    raise interrupted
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

                narrowed = ""
                if execution:
                    token = context.set(replace(execution, report=report_validation))
                async with factory(config_path=config_path, workspace=workspaces[index]) as bot:

                    async def generate(prompt: str, path: str = "") -> Any:
                        if path:
                            await progress.emit(index, "repairing")
                        return await _run_detailed_case_phase(
                            bot,
                            prompt,
                            session_key=f"{session_key}:module:{dispatch}:{index}{narrowed}"
                            + (f":{path}" if path else ""),
                            media_args={"media": media} if media else {},
                        )

                    if initial is None and not revision_instruction:
                        while remaining:
                            try:
                                result = await generate_targets(
                                    scoped_batch(batch, remaining), index + 1, prompt_for, generate
                                )
                                break
                            except ClarificationRequired as exc:
                                if not can_defer or not disputes.from_generation(batch, str(exc)):
                                    raise
                                narrowed = f":remaining:{uuid4().hex}"
                                batch = batches[index] = disputes.narrow(batch)
                                remaining = (
                                    [t for t in batch["targets"] if t["id"] not in kept]
                                    if rows
                                    else batch["targets"]
                                )
                                refs.update({t["id"]: t["pointRefs"] for t in batch["targets"]})
                                LOGGER.info(
                                    "functional_point_pending task_id=%s run_id=%s batch=%d pending=%d",
                                    execution.task_id,
                                    execution.run_id,
                                    index + 1,
                                    len(disputes.pending),
                                )
                        else:
                            result = '{"cases":[]}'
                        if rows:
                            combined = {"cases": rows + json.loads(result)["cases"]}
                            check_new_cases(combined, batch["targets"], module)
                            result = json.dumps(combined, ensure_ascii=False)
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
            except Exception as exc:
                stopping = True
                if isinstance(exc, (TimeoutError, ConnectionError)):
                    interrupted = exc
                if isinstance(exc, AgentOutputError) and exc.transient:
                    interrupted = exc
                    LOGGER.warning(
                        "functional_module_interrupted task_id=%s run_id=%s module_index=%d reason=%s",
                        execution.task_id if execution else "",
                        execution.run_id if execution else "",
                        index,
                        exc.reason,
                    )
                await progress.emit(index, "failed")
                raise
            finally:
                if token is not None:
                    context.reset(token)

    async with AsyncExitStack() as stack:
        directory = stack.enter_context(module_dispatch(workspace, dispatch))
        options = (
            dict(
                batches=batches,
                ownership=plan.targets,
                material=json.loads(source_text),
                scope=scope,
                factory=factory,
                config_path=config_path,
                directory=directory,
                session_key=session_key,
                skill_name=skill_name,
                media=media,
            )
            if plan
            else {}
        )
        pipeline = None
        if plan and len(batches) > 1:
            submit = await stack.enter_async_context(review_pool())
            pipeline = ModuleReviews(submit, options)

        refs = (
            {
                target["id"]: target["pointRefs"]
                for batch in batches
                for target in batch.get("targets") or []
            }
            if plan
            else {}
        )

        async def produce(index: int) -> str:
            output = await run_module(index)
            if pipeline and batches[index]["targets"]:
                batch_ids = {t["id"] for t in batches[index]["targets"]}
                rows = assign_case_ids(
                    json.loads(output)["cases"],
                    [c for c in restored if c["generationTargetId"] in batch_ids],
                )
                for row in rows:
                    row["sourcePoints"] = refs[row["generationTargetId"]]
                pipeline.start(index, rows)
            return output

        await progress.emit()
        # A dense batch arriving last can otherwise leave the other slot idle.
        # Stable indices preserve progress, checkpoint identity and final merge order.
        order = list(range(len(batches)))
        if plan:
            order.sort(key=lambda i: -size(batches[i]["targets"]))

        scheduled = {index: asyncio.create_task(produce(index)) for index in order}
        tasks = [scheduled[index] for index in range(len(batches))]
        try:
            try:
                outputs = await asyncio.gather(*tasks)
            except (AgentOutputError, TimeoutError, ConnectionError) as error:
                if not isinstance(error, AgentOutputError) or error.transient:
                    # Preserve in-flight batches that finish after the first transport failure.
                    # Queued slots exit without starting a new model request.
                    results = await asyncio.gather(*tasks, return_exceptions=True)
                    for result in results:
                        if isinstance(result, BaseException) and not (
                            isinstance(result, (TimeoutError, ConnectionError))
                            or isinstance(result, AgentOutputError)
                            and result.transient
                        ):
                            raise result
                    if pipeline:
                        # Only fully validated writer results were submitted for pre-review.
                        remember_draft(
                            [
                                row
                                for i in sorted(pipeline.pending)
                                for row in pipeline.pending[i][0]
                            ],
                            partial=True,
                        )
                raise
            if disputes.pending and not revision_instruction:
                point_set = disputes.active(point_set)
                criteria = point_set["acceptanceCriteria"]
            await progress.emit(status="merging")
            reusable_cases: list[Any] = list(restored)
            for index, output in enumerate(outputs):
                # Cross-module validation remains ordered and retains bounded repair.
                from .validation import validate_output

                try:
                    validate_output("detailed_cases", output, previous_cases=merged_cases)
                except (ValueError, TypeError):
                    output = await run_module(index, initial=output)
                parsed = json.loads(output)
                module = batches[index]["model_name"]
                removed.update(
                    {item["caseId"]: item["reason"] for item in parsed.get("removedCases") or []}
                )
                reusable_cases.extend(_remaining_cases(module_previous.get(module, []), parsed))
                merged_cases.extend(parsed["cases"])
            if pipeline:
                # Only carry identities forward for unchanged rows. A repaired batch
                # must pass a fresh local review, even if its title still matches.
                reusable_cases = [
                    c for i in sorted(pipeline.pending) for c in pipeline.pending[i][0]
                ]
            cases = assign_case_ids(merged_cases, reusable_cases)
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
                for pos, goal in enumerate(criteria):
                    owners = revision_owners.get(goal["id"])
                    if owners and owners <= removed.keys():
                        reason = "；".join(
                            f"删除用例 {key}：{removed[key]}" for key in sorted(owners)
                        )
                        criteria[pos] = dict(goal, exclusionReason=reason)
                by_key = {g["id"]: g for g in criteria}
                for case in cases:
                    for key in case.get("criterionSteps", {}):
                        ref = {"stage": "case_names", "pointId": by_key[key]["pointIds"][0]}
                        if ref not in case.setdefault("sourcePoints", []):
                            case["sourcePoints"].append(ref)
            issues = []
            if revision_instruction:
                issues = await recheck_revision(
                    cases=cases,
                    previous=previous_result,
                    batches=batches,
                    removed=set(removed),
                    material=generation_material(original_material),
                    scope=json.loads(requirement_analysis_json),
                    factory=factory,
                    config_path=config_path,
                    directory=directory,
                    session_key=session_key,
                    skill_name=skill_name,
                    media=media,
                    progress=progress,
                )
            elif plan and cases:
                remember_draft(cases, partial=False)
                try:
                    cases, issues = await review_cases(
                        cases=cases,
                        progress=progress,
                        pipeline=pipeline,
                        **options,
                    )
                except ReviewDispute as exc:
                    if not can_defer:
                        raise
                    disputes.from_review(exc)
                    LOGGER.info(
                        "functional_review_pending task_id=%s run_id=%s pending=%d",
                        execution.task_id,
                        execution.run_id,
                        len(disputes.pending),
                    )
                    raise RecheckPoints() from exc
            for case in cases:
                case.pop("generationTargetId", None)
            content: dict[str, Any] = {"cases": cases}
            if issues:
                content["reviewIssues"] = issues
            if history_planning is not None or previous_findings is not None:
                content["historicalCaseFindings"] = plan.findings if plan else previous_findings

            if previous_result.get("jointChecks"):
                content["jointChecks"] = previous_result["jointChecks"]

            if plan and history_planning and "verification" in history_planning:

                async def retention_review(prompt: str, phase: str) -> Any:
                    async with factory(config_path=config_path, workspace=workspace) as agent:
                        return await agent.run(prompt, session_key=f"{session_key}:{phase}")

                await finish_history_review(content, retention_review)
            if criteria:
                content["acceptanceEvidence"] = build_evidence(
                    criteria, cases, content.get("historicalCaseFindings", []), issues
                )
            else:
                for case in cases:
                    case.pop("criterionSteps", None)
            disputes.attach(content)
            attach_pending(content, original_material, original_points)
            counts = Counter(c["case_module"] for c in content["cases"])
            for module, batch in zip(progress.modules, batches, strict=True):
                module["caseCount"] = counts[batch["model_name"]]
            result = json.dumps(content, ensure_ascii=False)
            await progress.emit(status="completed", issueCount=len(content.get("reviewIssues", [])))
            return result
        except RecheckPoints:
            # Every writer and first-pass reviewer has completed at this boundary.
            raise
        except BaseException as error:
            stopping = True
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            await progress.stop(
                "canceled" if isinstance(error, asyncio.CancelledError) else "failed"
            )
            raise
