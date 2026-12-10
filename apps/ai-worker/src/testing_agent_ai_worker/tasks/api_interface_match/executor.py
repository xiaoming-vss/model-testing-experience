"""Run evidence extraction and bounded candidate assessment on frozen data."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from testing_agent_ai_worker.agent import create_agent, resolve_task_workspace, task_config_path
from testing_agent_ai_worker.agent.base import Agent
from testing_agent_ai_worker.config.models import AgentBackendConfig
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.models.execution import TaskProgress, TaskResult, TaskStatus
from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.skill_names import API_MATCH_SKILL
from testing_agent_ai_worker.tasks.api_interface_match.contracts import (
    ASSESSMENT_BATCH_SIZE,
    CAPTURE_MODE,
    RESULT_VERSION,
    CandidateAnalysis,
    MaterialAnalysis,
)
from testing_agent_ai_worker.tasks.api_interface_match.scope import (
    CandidateCatalog,
    format_scope_issues,
    frozen_scope,
    index,
    material_points,
    parse_json,
)
from testing_agent_ai_worker.tasks.output_repair import generate_validated
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError, strip_json_fence
from testing_agent_ai_worker.worker.runner import TaskExecutor

LOGGER = logging.getLogger("testing_agent_ai_worker")


def _dump(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _read_analysis(raw: str, blocks: dict) -> tuple[dict, dict, dict]:
    material = MaterialAnalysis.model_validate(parse_json(raw)).model_dump(
        by_alias=True, exclude_none=True
    )
    evidence, references = material_points(material, blocks)
    return material, evidence, references


def _assessments(raw: str, batch: dict) -> dict:
    rows = CandidateAnalysis.model_validate(parse_json(raw)).model_dump(by_alias=True)
    matches = index(rows["actionMatches"], "actionId")
    issues = []
    for position, (action_id, match) in enumerate(matches.items()):
        path = f"/actionMatches/{position}"
        entry = batch.get(action_id)
        if entry is None:
            issues.append(f"{path}/actionId 未在本批要点中声明")
            continue
        versions = {row["interfaceId"]: row["recordVersion"] for row in entry["catalog"]}
        allowed_evidence = {row["evidenceId"] for row in entry["evidence"]}
        seen = set()
        for offset, hit in enumerate(match["assessments"]):
            location = f"{path}/assessments/{offset}"
            ref = hit["candidateRef"]
            identifier = ref["interfaceId"]
            if versions.get(identifier) != ref["recordVersion"] or identifier in seen:
                issues.append(f"{location}/candidateRef 必须引用本要点唯一的候选 ID 和冻结版本")
            if not set(hit["evidenceIds"]) <= allowed_evidence:
                issues.append(f"{location}/evidenceIds 必须引用本要点的摘引")
            seen.add(identifier)
    if issues:
        raise ModelContractError(format_scope_issues(issues))
    return matches


def _capture_assessment(hit: dict, fit: str) -> dict:
    return {
        "candidateRef": hit["candidateRef"],
        "fit": fit,
        "evidenceIds": hit["evidenceIds"],
        "differences": [{"dimension": "business", "judgment": "supports", "note": hit["reason"]}],
    }


async def match_interfaces(
    *,
    frozen: dict,
    skill: bytes,
    agent: Agent,
    task: Task,
    report: Callable[[dict], None],
) -> dict:
    """Use distinct model sessions for material analysis and each candidate batch."""
    blocks, catalog = frozen_scope(frozen, API_MATCH_SKILL)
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
    ):
        prompt = (
            skill_text
            + "\n\n阶段："
            + phase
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

        def validate_response(raw: str):
            return validate(strip_json_fence(raw))

        log_call("started")
        status = "failed"
        try:
            raw = await generate_validated(
                stage="match",
                inputs=prompt,
                generate=lambda message: agent.run(
                    message, session_key=f"{task.session_key}:match:{suffix}"
                ),
                validate=validate_response,
                report=report_repair,
                repair_instruction="按校验信息修正当前阶段的完整 JSON，使用本批允许的引用和版本。",
                max_repairs=1,
            )
            result = validate_response(raw)
            status = "completed"
            return result
        finally:
            log_call(status)

    result: dict = {
        "schemaVersion": RESULT_VERSION,
        "matchMode": CAPTURE_MODE,
        "skillRevision": hashlib.sha256(skill).hexdigest(),
        "evidence": [],
        "scenarios": [],
        "actionMatches": [],
        "coverageGaps": [],
    }
    if not catalog:
        return result

    report({"status": "material_analysis"})
    material, evidence, references = await generate(
        "material_analysis",
        {"materialBlocks": list(blocks.values()), "materialItems": frozen["materialItems"]},
        MaterialAnalysis,
        lambda raw: _read_analysis(raw, blocks),
        "material",
        batch_index=1,
        batch_count=1,
        input_count=len(blocks),
    )
    search = CandidateCatalog(catalog)
    assessments: dict[str, list[dict]] = {}
    entries = []
    for point in material["points"]:
        action_id = point["actionId"]
        if references[action_id]:
            direct = search.direct_match(references[action_id])
            if direct is not None:
                assessments[action_id] = [
                    _capture_assessment(
                        {
                            "candidateRef": {
                                key: direct[key] for key in ("interfaceId", "recordVersion")
                            },
                            "evidenceIds": list(
                                dict.fromkeys(ref["evidenceId"] for ref in point["references"])
                            ),
                            "reason": "需求材料明确引用此接口",
                        },
                        "direct",
                    )
                ]
            continue
        entries.append(
            {
                "actionId": action_id,
                "verb": point["verb"],
                "object": point["object"],
                "evidence": [evidence[key] for key in dict.fromkeys(point["evidenceIds"])],
                "catalog": search.retrieve(point),
            }
        )

    offsets = range(0, len(entries), ASSESSMENT_BATCH_SIZE)
    for batch_no, offset in enumerate(offsets, start=1):
        batch = index(entries[offset : offset + ASSESSMENT_BATCH_SIZE], "actionId")
        report({"status": "candidate_analysis", "batchIndex": batch_no})
        matched = await generate(
            "candidate_analysis",
            {"actions": list(batch.values())},
            CandidateAnalysis,
            lambda raw: _assessments(raw, batch),
            str(batch_no),
            batch_index=batch_no,
            batch_count=len(offsets),
            input_count=len(batch),
            candidate_count=sum(len(row["catalog"]) for row in batch.values()),
        )
        for action_id, row in matched.items():
            assessments[action_id] = [
                _capture_assessment(hit, "semantic") for hit in row["assessments"]
            ]

    # The old wire envelope remains readable by the historical match API.
    result["evidence"] = list(evidence.values())
    for point in material["points"]:
        action_id = point["actionId"]
        sources = list(
            dict.fromkeys(evidence[key]["sourceBlockId"] for key in point["evidenceIds"])
        )
        result["scenarios"].append(
            {
                "scenarioId": action_id,
                "title": f"{point['verb']} {point['object']}",
                "sourceBlockIds": sources,
                "actions": [
                    {
                        "actionId": action_id,
                        "order": 1,
                        "verb": point["verb"],
                        "object": point["object"],
                        "required": True,
                        "sourceBlockIds": sources,
                        "references": point["references"],
                        "preconditions": [],
                    }
                ],
                "dependencies": [],
                "unresolved": [],
            }
        )
        result["actionMatches"].append(
            {
                "actionId": action_id,
                "assessments": assessments.get(action_id, []),
                "unresolved": [],
            }
        )
    if len(json.dumps(result, ensure_ascii=False).encode()) > 1_500_000:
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

        def report(_event: dict) -> None:
            progress_callback(
                TaskProgress(
                    task_id=task.task_id,
                    attempt_id=task.attempt_id,
                    current_stage="match",
                    local_only=True,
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
