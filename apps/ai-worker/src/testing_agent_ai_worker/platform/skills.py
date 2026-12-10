"""Fetch only the default skills needed by this execution into an isolated workspace."""

import hashlib
import json
import shutil
import tempfile
from pathlib import Path
from urllib.parse import quote

import httpx

from testing_agent_ai_worker.agent.paths import resolve_task_workspace
from testing_agent_ai_worker.config.models import AI_WORKER_TASKS_PATH
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.platform.task_paths import task_segment
from testing_agent_ai_worker.skill_names import (
    API_DESIGN_SKILL,
    API_EXTRACT_SKILL,
    API_GENERATE_SKILL,
    CASE_PLANNING_SKILL,
    CASE_RELATIONS_SKILL,
    CASE_VISUALIZATION_SKILL,
    CODE_RISK_SKILL,
    DETAILED_CASES_SKILL,
    HISTORICAL_REQUIREMENT_SKILL,
    HISTORICAL_TEST_CASE_SKILL,
    MATERIAL_SKILL,
    REPOSITORY_PROFILE_SKILL,
    REQUIREMENT_REVIEW_SKILL,
    SCOPE_SKILL,
    TEST_ORDER_GRAPH_SKILL,
    TEST_POINTS_SKILL,
    TEST_REPORT_SKILL,
    UI_SURFACE_SKILL,
    UI_SURFACE_VERIFY_SKILL,
    UI_YAML_SKILL,
)
from testing_agent_ai_worker.tasks.api_interface_match.contracts import match_skill
from testing_agent_ai_worker.tasks.requirement_analysis.document_type import extraction_skill

REQUIREMENT_SKILLS = {
    "requirement_review": REQUIREMENT_REVIEW_SKILL,
    "extracting_text": MATERIAL_SKILL,
    "historical_requirement_relations": HISTORICAL_REQUIREMENT_SKILL,
    "historical_test_case_verification": HISTORICAL_TEST_CASE_SKILL,
}
FUNCTIONAL_SKILLS = {
    "requirement_analysis": SCOPE_SKILL,
    "case_names": TEST_POINTS_SKILL,
    "detailed_cases": DETAILED_CASES_SKILL,
    "relation_analysis": CASE_RELATIONS_SKILL,
}
TASK_SKILLS = {
    "test_order_case_visualization": [CASE_VISUALIZATION_SKILL],
    "api_case_generate": [API_EXTRACT_SKILL, API_GENERATE_SKILL],
    "ui_case_generate": [UI_YAML_SKILL],
    "code_risk_analysis": [CODE_RISK_SKILL],
    "repository_profile": [REPOSITORY_PROFILE_SKILL],
    "test_report_generate": [TEST_REPORT_SKILL],
    "test_order_graph": [TEST_ORDER_GRAPH_SKILL],
}


def required_skills(task):
    if task.task_type == "api_interface_match":
        return [match_skill(task.payload.api_match_input or {})]
    if (
        task.task_type == "api_case_generate"
        and task.payload.metadata.get("apiWorkflowVersion") == "api_three_stage/1.0"
    ):
        names = {
            "interface_extract": API_EXTRACT_SKILL,
            "api_design": API_DESIGN_SKILL,
            "generate": API_GENERATE_SKILL,
        }
        if not task.checkpoint_enabled or task.current_stage not in names:
            raise UserFacingError("API 三阶段生成需要有效阶段及人工审核")
        return [names[task.current_stage]]
    if (
        task.task_type == "ui_case_generate"
        and task.payload.metadata.get("uiWorkflowVersion") == "ui_three_stage/1.0"
    ):
        from testing_agent_ai_worker.tasks.ui_case_generate.artifacts import UI_SKILLS

        if not task.checkpoint_enabled or task.current_stage not in UI_SKILLS:
            raise UserFacingError("UI 三阶段生成需要有效阶段及人工审核")
        if task.current_stage == "ui_surface" and task.payload.metadata.get("uiSurfaceMaterial"):
            return [UI_SURFACE_SKILL, UI_SURFACE_VERIFY_SKILL]
        return [UI_SKILLS[task.current_stage]]
    stages = {
        "requirement_analysis": REQUIREMENT_SKILLS,
        "functional_case_generate": FUNCTIONAL_SKILLS,
    }.get(task.task_type)
    if stages is not None:
        if task.task_type == "requirement_analysis":
            if task.payload.metadata.get("workflowVersion", 2) != 2:
                raise UserFacingError("不支持的需求分析工作流版本")
            if not task.checkpoint_enabled:
                raise UserFacingError("需求分析必须启用材料人工审核")
            name = stages.get(task.current_stage or "extracting_text")
            if name is None:
                raise UserFacingError("不支持的需求分析阶段")
            if (task.current_stage or "extracting_text") == "extracting_text":
                name = extraction_skill(task.payload.document_type)
            return [name]
        if task.checkpoint_enabled:
            name = stages.get(task.current_stage)
            if name == DETAILED_CASES_SKILL and task.config_json:
                config = json.loads(task.config_json)
                if (
                    isinstance(config, dict)
                    and config.get("historyCasePlanning")
                    and not config.get("revisionInstruction")
                ):
                    return [CASE_PLANNING_SKILL, name]
            return [name] if name else []
        names = list(stages.values())
        return names[:3]  # Non-checkpoint functional generation has no relation-analysis step.
    return TASK_SKILLS.get(task.task_type, [])


class SkillPreparer:
    def __init__(self, client, agent_config, worker_id):
        self.client, self.config, self.worker_id = client, agent_config, worker_id

    def __call__(self, task):
        names = required_skills(task)
        if not names:
            return
        workspace = resolve_task_workspace(self.config, task)
        workspace.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=".skills-", dir=workspace))
        try:
            for name in names:
                self._fetch(task, name, staging / name)
            target = workspace / "skills"
            if target.exists():
                shutil.rmtree(target)
            staging.rename(target)
        except httpx.HTTPStatusError as exc:
            # Do not put signed URLs or response payloads in task error messages.
            raise UserFacingError(
                f"获取默认 Skill 失败（HTTP {exc.response.status_code}），"
                f"请检查技能库及任务权限：{', '.join(names)}"
            ) from None
        finally:
            if staging.exists():
                shutil.rmtree(staging)

    def _fetch(self, task, name, target):
        base = f"{AI_WORKER_TASKS_PATH}/{task_segment(task.task_id)}/skills/{name}"
        query = "?workerId=" + quote(self.worker_id, safe="")
        manifest = self.client.get(base + query)
        entries = manifest.get("files", []) if manifest else []
        if not entries or len(entries) > 2000:
            raise UserFacingError(f"默认 Skill 文件清单为空或超限: {name}")
        seen, total = set(), 0
        for entry in entries:
            path = entry["path"]
            if (
                "\\" in path
                or ":" in path
                or any(ord(c) < 32 for c in path)
                or any(p in {"", ".", ".."} for p in path.split("/"))
                or path.casefold() in seen
            ):
                raise UserFacingError("技能文件路径不合法")
            seen.add(path.casefold())
            total += entry["size"]
            if entry["size"] < 0 or total > 1024 * 1024 * 1024:
                raise UserFacingError("技能文件超出大小限制")
            content = self.client.get_signed_file_bytes(
                base + "/files/" + quote(entry["fileId"], safe="") + query
            )
            if (
                len(content) != entry["size"]
                or hashlib.sha256(content).hexdigest() != entry["sha256"]
            ):
                raise UserFacingError(f"技能文件校验失败: {name}/{path}")
            output = target / path
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_bytes(content)
        if not (target / "SKILL.md").is_file():
            raise UserFacingError(f"默认 Skill 缺少 SKILL.md: {name}")
