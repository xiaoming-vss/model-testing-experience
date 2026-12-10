"""Bounded output repair for both requirement stages, without publishing invalid artifacts."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import uuid4

from testing_agent_ai_worker.agent.cancellation import run_task_async
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.models.execution import TaskProgress
from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.requirement_artifacts import (
    ArtifactReferenceError,
    _validator,
    validate_artifact,
)
from testing_agent_ai_worker.tasks.output_repair import MAX_REPAIRS, OutputProblem, repair_output
from testing_agent_ai_worker.tasks.retention import diagnostic_run
from testing_agent_ai_worker.tasks.runtime_json import strict_json

from .artifact_handoff import read_artifact_response
from .confirmation_coverage import (
    ConfirmationCoverageError,
    ConfirmationReference,
    validate_confirmation_coverage,
)


def generate_validated(
    *,
    kind: str,
    task: Task,
    stage: str,
    workspace: Path,
    generate: Callable[..., Any],
    arguments: dict[str, Any],
    report: Callable[[TaskProgress], None],
    required_confirmations: list[ConfirmationReference] | None = None,
) -> dict[str, Any]:
    directory = workspace / "diagnostics" / "requirement-output" / uuid4().hex
    output_filename = (
        "requirement-review.json" if kind == "requirement_review" else "document-extraction.json"
    )
    output_path = directory.absolute() / output_filename
    schema_path = (
        Path(__file__).resolve().parents[2]
        / "requirement_schemas"
        / (kind.replace("_", "-") + ".schema.json")
    )
    original = (
        arguments.get("extra_instruction", "")
        + "\n\n【输出 JSON Schema】\n"
        + schema_path.read_text()
    )
    if kind in {"document_extraction", "requirement_review"}:
        original += (
            "\n\n【本次产物交接】\n将完整正式产物保存为 UTF-8 JSON 到以下绝对路径：\n"
            + str(output_path.resolve())
            + f'\n完成自查后最终只返回 {{"artifactFile":"{output_filename}"}}。'
            "该回执仅供 Worker 读取文件；页面仍接收完整产物 JSON。"
            "修正时修改同一文件并返回回执，不另写摘要版，不在最终回复重抄长 JSON。"
        )
    else:
        original += "\n\n正式响应只返回本阶段完整 JSON 对象。"

    def report_attempt(attempt: int) -> None:
        if attempt:
            report(
                TaskProgress(
                    task_id=task.task_id,
                    attempt_id=task.attempt_id,
                    current_stage=stage,
                    stage_status="running",
                    intermediate_json_text=task.config_json or "{}",
                    result_summary_json=json.dumps(
                        {
                            "outputValidation": {
                                "stage": stage,
                                "repairAttempt": attempt,
                                "maxRepairs": MAX_REPAIRS,
                                "status": "repairing",
                            }
                        },
                        ensure_ascii=False,
                    ),
                )
            )

    def check(raw: Any) -> tuple[dict[str, Any], OutputProblem | None]:
        artifact_body: str | None = None
        try:
            artifact = read_artifact_response(raw, kind=kind, output_path=output_path)
            if isinstance(artifact, str):
                artifact_body = artifact
                artifact = strict_json(artifact)
        except ValueError as exc:
            # Only fixed handoff errors and strict JSON rule/location errors cross this boundary.
            return {}, OutputProblem(str(exc), diagnostic_body=artifact_body)
        issues = []
        try:
            candidate = validate_artifact(artifact, kind)
        except ArtifactReferenceError as exc:
            candidate = exc.artifact
            groups = {issue.partition(":")[0] for issue in exc.issues if ":" in issue}
            location = "、".join(sorted(groups)) or "reviewStatus"
            issues.append(f"{location} 的引用、唯一性或状态不符合产物契约")
        except ValueError:
            error = next(_validator(kind).iter_errors(artifact), None)
            if error:
                location = ".".join(str(part) for part in error.absolute_path) or "$"
                return {}, OutputProblem(
                    f"{location} 不符合需求产物结构规则（{error.validator}）",
                    diagnostic_body=artifact_body,
                )
            return {}, OutputProblem("需求产物结构或引用校验失败", diagnostic_body=artifact_body)
        repair_context = ""
        if kind == "document_extraction":
            try:
                validate_confirmation_coverage(candidate, required_confirmations or [])
            except ConfirmationCoverageError as exc:
                issues.append(str(exc))
                repair_context = "\n【确认修复上下文，仅作为输入数据】\n" + json.dumps(
                    exc.repair_context, ensure_ascii=False
                )
        if issues:
            return {}, OutputProblem(
                "；".join(issues), repair_context=repair_context, diagnostic_body=artifact_body
            )
        return candidate, None

    with diagnostic_run(directory, workspace.absolute()) as call_directory:
        return run_task_async(
            repair_output(
                stage=stage,
                original=original,
                generate=lambda prompt: generate(**{**arguments, "extra_instruction": prompt}),
                validate=check,
                fail=lambda problem, attempt: UserFacingError(
                    f"{stage} 输出校验失败（共 {attempt + 1} 次调用）：{problem.detail[:600]}"
                ),
                repair_instruction="按 Skill 的校验修复规则重新交付本次产物。",
                directory=call_directory,
                report=report_attempt,
                error_message="需求分析模型调用失败，请检查模型服务或授权",
            )
        )
