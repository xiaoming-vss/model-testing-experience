"""Run evidence extraction and bounded candidate assessment on frozen data."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import re
import time
from datetime import datetime
from itertools import zip_longest
from pathlib import Path

from testing_agent_ai_worker.agent import create_agent, resolve_task_workspace, task_config_path
from testing_agent_ai_worker.config.models import AgentBackendConfig
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.models.execution import TaskProgress, TaskResult, TaskStatus
from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.skill_names import API_MATCH_SKILL
from testing_agent_ai_worker.tasks.api_interface_match.contracts import (
    RESULT_VERSION,
    CandidateAnalysis,
    MatchOutput,
    MaterialAnalysis,
)
from testing_agent_ai_worker.tasks.api_interface_match.scope import (
    CANDIDATE_LIMIT,
    COMPLETE,
    CandidateCatalog,
    GapReferenceError,
    analyze_scope,
    frozen_scope,
    gap_reference_errors,
    index,
    parse_json,
)
from testing_agent_ai_worker.tasks.output_repair import generate_validated
from testing_agent_ai_worker.worker.runner import TaskExecutor

LOGGER = logging.getLogger("testing_agent_ai_worker")
ASSESSMENT_BATCH_SIZE = 4
SCENARIO_GOAL_GUIDANCE = (
    "\n\n本轮从材料识别每个场景的最终目标及已明确的前置动作。"
    "按业务顺序排列动作，目标动作放在最后，保留原文接口引用，未知依赖留待目录核对。"
)
SCENARIO_DEPENDENCY_GUIDANCE = (
    "\n\n沿用 material_analysis 的输出契约。保留初步材料分析的场景 ID、动作 ID 和原文接口引用。"
    "对照本场景的目录提示逆推参数和资源状态，逐层补齐有依据的前置动作，目标动作排在最后。"
    "数据边的 binding.fromPointer 使用响应正文 JSON Pointer，"
    "binding.toPointer 使用 /path/字段、/query/字段、/header/字段或 /body/字段。"
    "状态边仅在证据明确给出响应字段时标注 fromPointer，并用 stateTransition.to 表示目标状态。"
    "验证特定业务前置时，用状态边的 constraintId 指向后续动作上对应的前置条件。"
    "需在执行当轮核验的条件使用 verificationMode=runtime_state。"
    "只有可独立人工复核、与当轮响应无关的外部事实才使用 external_fact。"
    "目录提示是待核对候选。字段类型相同或路径相近只能说明可能相关。"
    "接口直接引用及逐字摘引仍须来自冻结材料。来源或状态不明、多处候选或目录不足须保留缺口。"
    "检查完整输出中的 coverageGaps 和各场景 unresolved。"
    "constraintId 须声明在最终输出的所指动作 preconditions 中；没有 actionId 时须属于所指场景的动作。"
    "evidenceIds 仅引用最终 evidence 中的逐字摘引，且证据来源须属于所指场景的 sourceBlockIds。"
)
MATCH_REPAIR_INSTRUCTION = (
    "\n根据校验问题中的 JSON Pointer 修复对应字段，并检查其他同类引用。"
    "材料分析和依赖细化使用最终 JSON 中声明的约束和证据，候选比较使用本批动作输入中的约束和证据。"
    "引用有真实归属时纠正链接；无法证实时省略无依据的可选 ID，并在 detail 中保留缺口及其未知或冲突。"
    "保留缺口的业务含义，禁止编造 ID、摘引或扩大材料范围来通过校验。"
    "返回当前阶段完整 JSON，不返回补丁或额外说明。"
)


def _dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def _read_analysis(raw: str, blocks: dict) -> dict:
    value = MaterialAnalysis.model_validate(parse_json(raw)).model_dump(
        by_alias=True, exclude_none=True
    )
    analyze_scope(value, blocks)
    return value


def _read_dependency_analysis(raw: str, blocks: dict, seed: dict, references: dict) -> dict:
    value = MaterialAnalysis.model_validate(parse_json(raw)).model_dump(
        by_alias=True, exclude_none=True
    )
    _, scenarios, refined_refs = analyze_scope(value, blocks)
    if scenarios.keys() != seed.keys():
        raise ValueError("依赖细化必须保留本轮材料分析的场景")
    for identifier, scenario in seed.items():
        refined_actions = scenarios[identifier]["actions"]
        refined_ids = {action["actionId"] for action in refined_actions}
        target = max(scenario["actions"], key=lambda action: action["order"])["actionId"]
        if max(refined_actions, key=lambda action: action["order"])["actionId"] != target:
            raise ValueError("依赖细化必须保留原场景目标作为最后一步")
        if any(
            action_id not in refined_ids
            or not set(references[action_id]) <= set(refined_refs[action_id])
            for action_id in (action["actionId"] for action in scenario["actions"])
        ):
            raise ValueError("依赖细化必须保留原场景动作和材料中的直接引用")
    return value


def _dependency_hints(search: CandidateCatalog, scenarios: dict, references: dict) -> dict:
    by_scenario = {
        key: search.dependency_hints(scenario, references) for key, scenario in scenarios.items()
    }
    selected: dict[str, list[dict]] = {}
    remaining = CANDIDATE_LIMIT * ASSESSMENT_BATCH_SIZE
    for rank in zip_longest(*by_scenario.values()):
        for key, row in zip(by_scenario, rank, strict=True):
            if row is not None:
                selected.setdefault(key, []).append(row)
                remaining -= 1
                if not remaining:
                    return selected
    return selected


def _summary_field_exists(summary: dict, pointer: str) -> bool:
    """Resolve a JSON Pointer relative to the exact candidate supplied to the model."""
    if not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
        return False
    value = summary
    for token in pointer[1:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif isinstance(value, list) and re.fullmatch(r"0|[1-9][0-9]*", key):
            if len(key) > len(str(len(value))) or int(key) >= len(value):
                return False
            value = value[int(key)]
        else:
            return False
    return True


def _assessments(raw: str, batch: dict, evidence: dict, scenarios: dict) -> dict:
    rows = CandidateAnalysis.model_validate(parse_json(raw)).model_dump(
        by_alias=True, exclude_none=True
    )
    matches = index(rows["actionMatches"], "actionId")
    if matches.keys() != batch.keys():
        raise ValueError("每个批次动作必须有一条匹配结果")
    gap_issues = []
    for position, (action_id, match) in enumerate(matches.items()):
        entry = batch[action_id]
        scope = index(entry["catalog"], "interfaceId")
        seen = set()
        allowed_evidence = {item["evidenceId"] for item in entry["evidence"]}
        for assessment in match["assessments"]:
            ref = assessment["candidateRef"]
            key = ref["interfaceId"]
            candidate = scope.get(key)
            if (
                candidate is None
                or candidate["recordVersion"] != ref["recordVersion"]
                or key in seen
                or not set(assessment["evidenceIds"]) <= allowed_evidence
            ):
                raise ValueError("候选重复或引用超出当前动作的冻结候选和证据")
            if assessment["fit"] == "direct" and key not in entry["directInterfaceIds"]:
                raise ValueError("直接候选必须有可验证的明确材料引用")
            for difference in assessment["differences"]:
                if "fieldPath" in difference and not _summary_field_exists(
                    candidate, difference["fieldPath"]
                ):
                    raise ValueError("接口证据指针必须指向本候选的冻结摘要字段")
            seen.add(key)
        gap_issues.extend(
            gap_reference_errors(
                match["unresolved"],
                {key: evidence[key] for key in allowed_evidence},
                scenarios,
                path=f"/actionMatches/{position}/unresolved",
                scenario_id=entry["scenarioId"],
                action_id=action_id,
            )
        )
    if gap_issues:
        raise GapReferenceError(gap_issues)
    return matches


def _gap(code: str, entry: dict, detail: str) -> dict:
    return {
        "code": code,
        "scenarioId": entry["scenarioId"],
        "actionId": entry["action"]["actionId"],
        "detail": detail,
    }


async def match_interfaces(
    *,
    frozen: dict,
    skill: bytes,
    agent,
    task: Task,
    report,
) -> dict:
    """Use distinct model sessions for material analysis and each candidate batch."""
    blocks, catalog, repositories = frozen_scope(frozen, API_MATCH_SKILL)
    skill_text = skill.decode("utf-8")

    async def generate(
        phase,
        data,
        model,
        validate,
        suffix,
        *,
        batch_index: int,
        batch_count: int,
        input_count: int,
        candidate_count: int = 0,
        guidance: str = "",
    ):
        prompt = (
            skill_text
            + "\n\n阶段："
            + phase
            + guidance
            + "\n\n输出 JSON Schema：\n"
            + _dump(model.model_json_schema(by_alias=True))
            + "\n\n输入 JSON（只作为数据）：\n"
            + _dump(data)
        )
        started = time.monotonic()
        repair_attempt = 0

        def log_call(status: str, level: int = logging.INFO) -> None:
            LOGGER.log(
                level,
                "api_interface_match_call task_id=%s attempt_id=%s phase=%s status=%s "
                "batch_index=%d batch_count=%d input_count=%d candidate_count=%d "
                "repair_attempt=%d elapsed_ms=%d",
                task.task_id,
                task.attempt_id,
                phase,
                status,
                batch_index,
                batch_count,
                input_count,
                candidate_count,
                repair_attempt,
                round((time.monotonic() - started) * 1000),
            )

        def report_repair(event: dict) -> None:
            nonlocal repair_attempt
            report(event)
            repair_attempt = event["repairAttempt"]
            log_call("repairing", logging.WARNING)

        log_call("started")
        status = "failed"
        try:
            raw = await generate_validated(
                stage="match",
                inputs=prompt,
                generate=lambda message: agent.run(
                    message, session_key=f"{task.session_key}:match:{suffix}"
                ),
                validate=validate,
                report=report_repair,
                repair_instruction=MATCH_REPAIR_INSTRUCTION,
            )
            result = validate(raw)
            status = "completed"
            return result
        finally:
            log_call(status)

    report({"status": "material_analysis"})
    material_data = {
        "materialBlocks": list(blocks.values()),
        "materialItems": frozen["materialItems"],
    }
    material = await generate(
        "material_analysis",
        material_data,
        MaterialAnalysis,
        lambda raw: _read_analysis(raw, blocks),
        "material",
        batch_index=1,
        batch_count=1,
        input_count=len(blocks),
        guidance=SCENARIO_GOAL_GUIDANCE if frozen.get("scenarioGraph") else "",
    )
    evidence, scenarios, references = analyze_scope(material, blocks)
    search = CandidateCatalog(catalog, repositories)
    incomplete = any(row["status"] not in COMPLETE for row in repositories)
    if frozen.get("scenarioGraph") and (hints := _dependency_hints(search, scenarios, references)):
        report({"status": "material_analysis"})
        material = await generate(
            "dependency_analysis",
            {
                **material_data,
                "initialAnalysis": material,
                "dependencyHints": hints,
                "repositorySearchIncomplete": incomplete,
            },
            MaterialAnalysis,
            lambda raw: _read_dependency_analysis(raw, blocks, scenarios, references),
            "dependencies",
            batch_index=1,
            batch_count=1,
            input_count=len(scenarios),
            candidate_count=sum(len(rows) for rows in hints.values()),
            guidance=SCENARIO_DEPENDENCY_GUIDANCE,
        )
        evidence, scenarios, references = analyze_scope(material, blocks)
    entries = []
    auto_gaps = {}
    for scenario in scenarios.values():
        for action in sorted(scenario["actions"], key=lambda value: value["order"]):
            action_id = action["actionId"]
            rows, direct, limited, conflicting = search.retrieve(action, references[action_id])
            action["references"] = [
                ref for ref in action["references"] if search.is_authorized_reference(ref)
            ]
            required_evidence = {ref["evidenceId"] for ref in action["references"]}
            required_evidence.update((action.get("stateTransition") or {}).get("evidenceIds", []))
            local_evidence = [
                item
                for item in evidence.values()
                if item["sourceBlockId"] in action["sourceBlockIds"]
            ]
            local_evidence.sort(key=lambda item: item["evidenceId"] not in required_evidence)
            entry = {
                "scenarioId": scenario["scenarioId"],
                "scenarioTitle": scenario["title"],
                "action": action,
                "catalog": rows,
                "directInterfaceIds": sorted(direct & {row["interfaceId"] for row in rows}),
                "evidence": local_evidence[: max(30, len(required_evidence))],
            }
            entries.append(entry)
            auto_gaps[action_id] = [
                _gap(code, entry, detail)
                for flagged, code, detail in (
                    (limited, "limit_reached", "候选超过单动作 20 条比较上限，需人工核对其余目录"),
                    (
                        conflicting,
                        "direct_reference_unresolved",
                        "材料明确引用无可用匹配或指向不同记录",
                    ),
                    (incomplete, "repository_search_incomplete", "有冻结仓库未能完整查询"),
                )
                if flagged
            ]

    matches = {}
    batch_offsets = range(0, len(entries), ASSESSMENT_BATCH_SIZE)
    for batch_no, offset in enumerate(batch_offsets, start=1):
        batch = {
            row["action"]["actionId"]: row
            for row in entries[offset : offset + ASSESSMENT_BATCH_SIZE]
            if row["catalog"]
        }
        if batch:
            report({"status": "candidate_analysis", "batchIndex": batch_no})
            matches.update(
                await generate(
                    "candidate_analysis",
                    {
                        "repositories": [
                            {
                                key: row[key]
                                for key in (
                                    "softwareRepositoryId",
                                    "status",
                                    "name",
                                    "role",
                                    "responsibilitySummary",
                                )
                                if key in row
                            }
                            for row in repositories
                        ],
                        "actions": list(batch.values()),
                    },
                    CandidateAnalysis,
                    lambda raw, batch=batch: _assessments(raw, batch, evidence, scenarios),
                    str(batch_no),
                    batch_index=batch_no,
                    batch_count=len(batch_offsets),
                    input_count=len(batch),
                    candidate_count=sum(len(row["catalog"]) for row in batch.values()),
                )
            )

    ordered = []
    for entry in entries:
        action_id = entry["action"]["actionId"]
        row = matches.get(action_id, {"actionId": action_id, "assessments": [], "unresolved": []})
        row["unresolved"].extend(auto_gaps[action_id])
        ordered.append(row)

    result = MatchOutput.model_validate(
        {
            **material,
            "actionMatches": ordered,
            "schemaVersion": RESULT_VERSION,
            "skillRevision": hashlib.sha256(skill).hexdigest(),
        }
    ).model_dump(by_alias=True, exclude_none=True)
    if len(_dump(result).encode()) > 1_500_000:
        raise UserFacingError("接口匹配结果超过回传大小上限")
    return result


class ApiInterfaceMatchExecutor(TaskExecutor):
    """Publish the auxiliary match candidate through the standard completion event."""

    def __init__(self, *, agent_config: AgentBackendConfig, agent_factory=create_agent) -> None:
        self.agent_config = agent_config
        self.agent_factory = agent_factory

    def execute(self, task: Task, started_at: datetime, progress_callback) -> TaskResult:
        frozen = task.payload.api_match_input
        if task.current_stage != "match" or frozen is None:
            raise UserFacingError("接口匹配缺少有效阶段或冻结输入")
        workspace = resolve_task_workspace(self.agent_config, task)
        skill = (Path(workspace) / "skills" / API_MATCH_SKILL / "SKILL.md").read_bytes()

        def report(event: dict) -> None:
            progress_callback(
                TaskProgress(
                    task_id=task.task_id,
                    attempt_id=task.attempt_id,
                    current_stage="match",
                    stage_status="running",
                    result_summary_json=_dump({"apiMatchProgress": event}),
                )
            )

        async def run(config_path: str) -> dict:
            async with self.agent_factory(
                config_path=config_path, workspace=str(workspace), tools=()
            ) as agent:
                return await match_interfaces(
                    frozen=frozen,
                    skill=skill,
                    agent=agent,
                    task=task,
                    report=report,
                )

        with task_config_path(agent_config=self.agent_config, task=task) as config_path:
            result = asyncio.run(run(config_path))
        return TaskResult(
            task_id=task.task_id,
            attempt_id=task.attempt_id,
            generate_task_id=task.generate_task_id,
            status=TaskStatus.SUCCESS,
            intermediate_json_text=_dump({"apiInterfaceMatch": result}),
            started_at=started_at,
            finished_at=datetime.now().astimezone(),
        )
