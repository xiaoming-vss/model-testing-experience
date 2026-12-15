"""Execute one frozen performance stage through the shared agent and checkpoint protocol."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

from testing_agent_ai_worker.agent import create_agent
from testing_agent_ai_worker.agent.cancellation import run_task_async
from testing_agent_ai_worker.agent.config_builder import task_config_path
from testing_agent_ai_worker.agent.paths import resolve_task_workspace
from testing_agent_ai_worker.agent.prompt import build_skill_message
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.models.execution import (
    TaskCheckpoint,
    TaskResult,
    TaskStatus,
    report_checkpoint,
)
from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.platform.revision_attachments import (
    load_revision_images,
    revision_image_paths,
)
from testing_agent_ai_worker.tasks.git_workspace import (
    cleanup_task_run_root,
    prepare_task_run_root,
    task_run_root,
)
from testing_agent_ai_worker.tasks.output_repair import generate_validated
from testing_agent_ai_worker.tasks.perf_audit import run_audit
from testing_agent_ai_worker.tasks.perf_contract import STAGES, validate, validate_shape
from testing_agent_ai_worker.tasks.runtime_json import (
    ModelContractError,
    strict_json,
    strip_json_fence,
)
from testing_agent_ai_worker.tasks.ui_case_generate.repository_source import (
    build_credentials_fetcher,
    checkout_binding,
)
from testing_agent_ai_worker.worker.runner import TaskExecutor

SKILLS = {
    "perf_scenarios": "mtx-analyze-performance-scenarios",
    "perf_plans": "mtx-design-performance-test-plan",
    "perf_cases": "mtx-generate-performance-test-case",
}
FIELDS = {"perf_scenarios": "perfScenarios", "perf_plans": "perfPlans", "perf_cases": "resultYaml"}


def checkout_sources(task, pins, credentials, agent_config, config) -> dict[str, Path]:
    expected = [
        {"branch": b.branch, "commit": b.head_commit, "softwareRepositoryId": b.binding_id}
        for b in task.bindings
    ]
    if pins != expected or len({b.binding_id for b in task.bindings}) != len(pins):
        raise UserFacingError("源码提交与本次冻结输入不一致")
    run = prepare_task_run_root(agent_config, task)
    roots = {}
    for n, binding in enumerate(task.bindings):
        root = run / f"source-{n}"
        checkout_binding(binding, binding.head_commit, credentials, root, config)
        roots[binding.binding_id] = root
    return roots


def verify_evidence(value: dict[str, Any], roots: dict[str, Path]) -> None:
    for scenario in value.get("scenarios", []):
        for evidence in scenario["evidence"]:
            if evidence["kind"] != "code":
                continue
            root = roots.get(evidence.get("pin", {}).get("softwareRepositoryId"))
            if root is None:
                raise ValueError("未选择仓库")
            path = (root / evidence["path"]).resolve()
            if not path.is_relative_to(root.resolve()) or not path.is_file():
                raise ValueError("证据文件不存在")
            with path.open(encoding="utf-8", errors="replace") as stream:
                for line, _ in enumerate(stream, 1):
                    if line == evidence["endLine"]:
                        break
                else:
                    raise ValueError("证据行号超出文件")


class PerfGenerationExecutor(TaskExecutor):
    def __init__(self, *, agent_config, client, checkout_config, attachment_downloader):
        self.agent_config = agent_config
        self.fetch = build_credentials_fetcher(client)
        self.checkout_config = checkout_config
        self.downloader = attachment_downloader

    def execute(self, task: Task, started_at: datetime, progress_callback) -> TaskResult | None:
        stage = task.current_stage
        if stage not in SKILLS or not task.checkpoint_enabled:
            raise UserFacingError("性能生成阶段或审核模式无效")
        cfg = strict_json(task.config_json)
        src = cfg["perfInput"]
        validate_shape(STAGES[stage][0], src)
        workspace = resolve_task_workspace(self.agent_config, task)
        roots: dict[str, Path] = {}
        success = False
        try:
            if src.get("pins"):
                roots = checkout_sources(
                    task, src["pins"], self.fetch(task), self.agent_config, self.checkout_config
                )

            def check(raw):
                value = strict_json(strip_json_fence(raw))
                try:
                    validate(stage, src, value)
                    verify_evidence(value, roots)
                except ValueError as exc:
                    raise ModelContractError(str(exc)) from exc

            instruction = ""
            media = []
            if cfg.get("revisionInstruction") and not cfg.get("perfReviewOnly"):
                instruction = "基于原候选继续优化，返回完整产物。" + json.dumps(
                    {
                        "candidate": cfg.get(FIELDS[stage]),
                        "instruction": cfg["revisionInstruction"],
                    },
                    ensure_ascii=False,
                )
                media = revision_image_paths(
                    load_revision_images(
                        task_id=task.task_id,
                        workspace=workspace,
                        config=cfg,
                        downloader=self.downloader,
                    )
                )
            source_hint = ""
            if roots:
                source_hint = (
                    "\n源码目录（softwareRepositoryId 对应的工作区相对路径）"
                    + json.dumps(
                        {key: str(root.relative_to(workspace)) for key, root in roots.items()}
                    )
                )
            prompt = build_skill_message(
                skill_name=SKILLS[stage],
                body_text=json.dumps(src, ensure_ascii=False),
                extra_instruction=instruction + source_hint,
            )

            async def generate(config_path):
                async def call(phase, text, validator) -> str:
                    async with create_agent(
                        config_path=config_path,
                        workspace=str(workspace),
                        tools=("read", "grep", "find", "ls") if phase == "draft" or roots else (),
                    ) as bot:
                        raw, _ = await generate_validated(
                            stage=stage,
                            inputs=text,
                            generate=lambda msg: bot.run(
                                msg,
                                session_key=task.session_key + ":" + phase,
                                **({"media": media} if media and phase == "draft" else {}),
                            ),
                            validate=validator,
                            repair_instruction={
                                "fix": "仅返回完整 edits JSON。方案仅允许 /name、/datasets、/load、/origins、/stopConditions 整字段替换，停止条件逐字保留后追加。跳过无把握的修改。",
                                "review": "仅返回完整的 reviewed 和 issues JSON 对象。",
                                "verify": "仅返回完整的 reviewed 和 issues JSON 对象。",
                            }.get(phase, "返回完整阶段产物 JSON，不得只返回补丁。"),
                        )
                        return raw

                if cfg.get("perfReviewOnly"):
                    draft = cfg[FIELDS[stage]]
                    check(json.dumps(draft, ensure_ascii=False))
                else:
                    raw = await call("draft", prompt, check)
                    draft = strict_json(strip_json_fence(raw))
                return await run_audit(stage, src, draft, check, call, source_hint)

            with task_config_path(agent_config=self.agent_config, task=task) as config_path:
                output, audit = run_task_async(generate(config_path))
            identity = {
                "task_id": task.task_id,
                "attempt_id": task.attempt_id,
                "result_summary_json": json.dumps({"perfAudit": audit}, ensure_ascii=False),
            }
            intermediate = {k: cfg[k] for k in FIELDS.values() if k in cfg}
            if stage != "perf_cases":
                intermediate[FIELDS[stage]] = output
                report_checkpoint(
                    progress_callback,
                    TaskCheckpoint(
                        **identity,
                        current_stage=stage,
                        intermediate_json_text=json.dumps(intermediate, ensure_ascii=False),
                    ),
                )
                success = True
                return None
            success = True
            return TaskResult(
                **identity,
                generate_task_id=task.generate_task_id,
                status=TaskStatus.SUCCESS,
                intermediate_json_text=json.dumps(intermediate, ensure_ascii=False),
                output_yaml=json.dumps(output, ensure_ascii=False),
                started_at=started_at,
                finished_at=datetime.now().astimezone(),
            )
        finally:
            if src.get("pins") and task_run_root(self.agent_config, task).exists():
                cleanup_task_run_root(
                    task_run_root(self.agent_config, task),
                    success=success,
                    retention_hours=self.checkout_config.workspace_retention_hours,
                )
