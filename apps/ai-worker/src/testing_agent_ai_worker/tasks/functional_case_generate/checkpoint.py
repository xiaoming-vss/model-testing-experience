"""Functional checkpoint-stage resume logic."""

from __future__ import annotations

import json
from datetime import datetime

from testing_agent_ai_worker.agent.cancellation import run_task_async
from testing_agent_ai_worker.agent.prompt import distinct_instruction
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.models.execution import TaskResult, TaskStatus, report_checkpoint
from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.platform.revision_attachments import (
    load_revision_images,
    revision_attachment_note,
    revision_image_paths,
)
from testing_agent_ai_worker.skill_names import (
    CASE_RELATIONS_SKILL,
    DETAILED_CASES_SKILL,
    SCOPE_SKILL,
    TEST_POINTS_SKILL,
)
from testing_agent_ai_worker.tasks.adopted_feedback import functional_material
from testing_agent_ai_worker.tasks.functional_case_generate.chain import (
    _build_functional_case_names_body,
    _build_functional_relation_body,
)
from testing_agent_ai_worker.tasks.functional_case_generate.summary import (
    build_checkpoint,
    build_config_json,
    build_result_summary_json,
)
from testing_agent_ai_worker.tasks.functional_case_generate.validation import validate_output

from .module_execution import report_preparation
from .point_revision import build_point_revision

EMPTY_CASES_JSON = '{"cases":[]}'
FUNCTIONAL_SKILLS = {
    "requirement_analysis": SCOPE_SKILL,
    "case_names": TEST_POINTS_SKILL,
    "detailed_cases": DETAILED_CASES_SKILL,
    "relation_analysis": CASE_RELATIONS_SKILL,
}


def functional_stage_skill(task: Task) -> str:
    """Validate the functional phase snapshot and return its Skill."""
    if not task.checkpoint_enabled or task.current_stage not in FUNCTIONAL_SKILLS:
        raise UserFacingError("功能用例生成需要有效阶段及人工审核")
    return FUNCTIONAL_SKILLS[task.current_stage]


def execute_checkpoint_task(
    *,
    task: Task,
    started_at: datetime,
    progress_callback,
    config_path: str | None,
    workspace,
    skill_name: str,
    skill_runner,
    detailed_batch_runner,
    attachment_downloader=None,
    recovery_session: str | None = None,
) -> TaskResult | None:
    """执行 checkpoint 模式的阶段恢复。"""

    stage = task.current_stage
    try:
        config = _read_checkpoint_config(task)
    except ValueError:
        if stage != "requirement_analysis":
            raise
        # Initial analysis historically ignores malformed legacy config.
        config = {}
    revision = ""
    if stage != "relation_analysis":
        revision = _optional_config_json_text(config, "revisionInstruction").strip()
    media: list[str] = []
    extra_instruction = distinct_instruction(task.payload.extra_instruction, revision)
    attachment_note = ""
    if revision:
        images = load_revision_images(
            task_id=task.task_id,
            workspace=workspace,
            config=config,
            downloader=attachment_downloader,
        )
        media = revision_image_paths(images)
        attachment_note = revision_attachment_note(images)

    if stage == "detailed_cases" and config.get("adoptedFeedback") and not recovery_session:
        report_preparation("inputs")
    source_text = task.payload.source_content
    draft = config.get("reviewDraft") if stage == "detailed_cases" and not revision else None
    if draft:
        material = json.loads(source_text)
        material["effectiveDecisions"] = draft["effectiveDecisions"]
        source_text = json.dumps(material, ensure_ascii=False)
    elif stage != "relation_analysis":
        source_text = functional_material(
            source_text,
            config.get("adoptedFeedback", []),
            workspace=workspace,
            config_path=config_path,
            session_key=recovery_session or task.session_key,
        )

    def revision_input(source: str, field: str) -> str:
        if not revision:
            return source
        current = _require_config_json_text(config, field, stage)
        return (
            f"{source}\n\n【当前阶段产物】\n{current}\n\n【本轮优化要求】\n"
            f"{revision}{attachment_note}\n请输出优化后的完整阶段产物。"
        )

    if stage == "requirement_analysis":
        requirement_analysis_json = _resolve_text_result(
            skill_runner(
                input_text=revision_input(source_text, "requirementAnalysis"),
                session_key=task.session_key,
                skill_name=skill_name,
                config_path=config_path,
                workspace=str(workspace),
                extra_instruction=extra_instruction,
                **({"media": media} if media else {}),
            )
        )
        report_checkpoint(
            progress_callback,
            build_checkpoint(
                task,
                current_stage=stage,
                requirement_analysis_json=requirement_analysis_json,
                case_names_json="",
                detailed_cases_json=EMPTY_CASES_JSON,
            ),
        )
        return None

    if stage != "relation_analysis":
        requirement_analysis_json = _require_config_json_text(config, "requirementAnalysis", stage)
        validate_output("requirement_analysis", requirement_analysis_json)
    if stage == "case_names":
        point_revision = None
        if revision:
            previous = json.loads(_require_config_json_text(config, "caseNames", stage))
            point_revision = build_point_revision(revision, previous)
        case_names_json = _resolve_text_result(
            skill_runner(
                input_text=revision_input(
                    _build_functional_case_names_body(
                        source_text=source_text,
                        analysis_json=requirement_analysis_json,
                    ),
                    "caseNames",
                ),
                session_key=task.session_key,
                skill_name=skill_name,
                config_path=config_path,
                workspace=str(workspace),
                extra_instruction=extra_instruction,
                **({"media": media} if media else {}),
                **(
                    {
                        "is_revision": True,
                        "point_revision": point_revision,
                        "previous_points": previous["testPoints"],
                        "previous_criteria": previous.get("acceptanceCriteria"),
                    }
                    if point_revision
                    else {}
                ),
            )
        )
        report_checkpoint(
            progress_callback,
            build_checkpoint(
                task,
                current_stage=stage,
                requirement_analysis_json=requirement_analysis_json,
                case_names_json=case_names_json,
                detailed_cases_json=EMPTY_CASES_JSON,
            ),
        )
        return None

    if stage == "detailed_cases":
        case_names_json = _require_config_json_text(config, "caseNames", stage)
        previous_cases_json = (
            _require_config_json_text(config, "resultYaml", stage) if revision else ""
        )
        detailed_cases_json = _resolve_text_result(
            detailed_batch_runner(
                source_text=source_text,
                requirement_analysis_json=requirement_analysis_json,
                case_names_json=case_names_json,
                session_key=recovery_session or task.session_key,
                skill_name=skill_name,
                config_path=config_path,
                workspace=str(workspace),
                extra_instruction=extra_instruction,
                **({"review_draft": draft} if draft else {}),
                **(
                    {"history_planning": config["historyCasePlanning"]}
                    if not revision and "historyCasePlanning" in config
                    else {}
                ),
                **(
                    {
                        "current_cases_json": previous_cases_json,
                        "revision_instruction": revision + attachment_note,
                    }
                    if revision
                    else {}
                ),
                **({"media": media} if media else {}),
            )
        )
        config_json = build_config_json(
            requirement_analysis_json=requirement_analysis_json,
            case_names_json=case_names_json,
        )
        return TaskResult(
            task_id=task.task_id,
            attempt_id=task.attempt_id,
            generate_task_id=task.generate_task_id,
            status=TaskStatus.SUCCESS,
            intermediate_json_text=config_json,
            output_yaml=detailed_cases_json,
            result_summary_json=build_result_summary_json(
                task=task,
                status=TaskStatus.SUCCESS,
                config_json=config_json,
                detailed_cases_json=detailed_cases_json,
                previous_cases_json=previous_cases_json,
                error_message=None,
            ),
            started_at=started_at,
            finished_at=datetime.now().astimezone(),
        )

    assert stage == "relation_analysis"
    cases_json = _require_config_json_text(config, "resultYaml", stage)
    case_ids = _relation_case_ids(cases_json)
    relation_json = _resolve_text_result(
        skill_runner(
            input_text=_build_functional_relation_body(
                material_json=task.payload.source_content,
                cases_json=cases_json,
            ),
            session_key=task.session_key,
            skill_name=skill_name,
            config_path=config_path,
            workspace=str(workspace),
            expected_case_ids=case_ids,
        )
    )
    # 已派发的旧图谱尝试仍需原样回传冻结字段，模型输入只读取材料与用例。
    config_json = build_config_json(
        requirement_analysis_json=_optional_config_json_text(config, "requirementAnalysis"),
        case_names_json=_optional_config_json_text(config, "caseNames"),
        relations_json=relation_json,
    )
    # 关系产物只进 configJson.caseRelations，不写入 resultYaml，避免覆盖已确认用例。
    return TaskResult(
        task_id=task.task_id,
        attempt_id=task.attempt_id,
        generate_task_id=task.generate_task_id,
        status=TaskStatus.SUCCESS,
        intermediate_json_text=config_json,
        output_yaml="",
        result_summary_json=build_result_summary_json(
            task=task,
            status=TaskStatus.SUCCESS,
            config_json=config_json,
            detailed_cases_json=cases_json,
            relations_json=relation_json,
            error_message=None,
        ),
        started_at=started_at,
        finished_at=datetime.now().astimezone(),
    )


def _resolve_runner_result(result):
    if hasattr(result, "__await__"):
        return run_task_async(result)
    return result


def _resolve_text_result(result) -> str:
    resolved = _resolve_runner_result(result)
    if not isinstance(resolved, str):
        raise ValueError("stage runner result must be text")
    return resolved


def _relation_case_ids(cases_json: str) -> list[str]:
    """图谱关联按输入顺序逐条映射 case_id，缺失平台编号时直接失败。"""

    try:
        payload = json.loads(cases_json)
    except ValueError as exc:
        raise UserFacingError("图谱分析阶段的用例 JSON 无法解析") from exc
    cases = payload.get("cases") if isinstance(payload, dict) else None
    if not isinstance(cases, list):
        raise UserFacingError("图谱分析阶段的用例 JSON 必须包含 cases 数组")
    case_ids: list[str] = []
    for case in cases:
        case_id = str(case.get("case_id") or "").strip() if isinstance(case, dict) else ""
        if not case_id:
            raise UserFacingError(
                "完整测试用例必须全部携带平台签发的 case_id，请重新生成用例后再生成图谱"
            )
        case_ids.append(case_id)
    return case_ids


def _read_checkpoint_config(task: Task) -> dict[str, object]:
    if not task.config_json.strip():
        return {}
    parsed = json.loads(task.config_json)
    if not isinstance(parsed, dict):
        raise UserFacingError("configJson 顶层必须是对象")
    return parsed


def _optional_config_json_text(config: dict[str, object], field_name: str) -> str:
    value = config.get(field_name)
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False)


def _require_config_json_text(
    config: dict[str, object],
    field_name: str,
    stage: str,
) -> str:
    value = _optional_config_json_text(config, field_name).strip()
    if not value:
        raise UserFacingError(f"{stage} 阶段缺少 configJson.{field_name}")
    return value
