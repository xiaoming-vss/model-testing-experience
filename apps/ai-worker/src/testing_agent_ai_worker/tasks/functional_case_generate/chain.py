"""Functional test case generation agent chain."""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from testing_agent_ai_worker.agent import create_agent
from testing_agent_ai_worker.agent.prompt import build_skill_message
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.skill_names import CASE_RELATIONS_SKILL, SCOPE_SKILL, TEST_POINTS_SKILL

from .confirmed_rules import with_decisions
from .module_execution import module_dispatch, prepare_module_workspace
from .pending_material import generation_material
from .point_revision import PointRevision
from .traceable_review import generate_traceable_points
from .validation import OutputValidationError, block_gaps, generate_validated, validate_output


def _analysis_material(text: str) -> dict[str, Any] | None:
    """Extract material from the beginning of a stage input, before revision text."""
    try:
        value, _ = json.JSONDecoder().raw_decode(text.lstrip())
    except (ValueError, TypeError):
        return None
    if isinstance(value, dict) and value.get("artifactType") == "readable_requirement_material":
        return value
    return None


def _traceable_inputs(text: str) -> tuple[dict, dict]:
    """Read the frozen JSON values before any optional revision instructions."""
    decoder = json.JSONDecoder()
    material_text = text.split("【需求材料】", 1)[1].lstrip()
    material, end = decoder.raw_decode(material_text)
    tail = material_text[end:].lstrip()
    marker = "【需求分析结果 JSON】"
    if not tail.startswith(marker):
        raise UserFacingError("测试点缺少冻结的测试范围分析")
    scope, _ = decoder.raw_decode(tail[len(marker) :].lstrip())
    if not isinstance(material, dict) or not isinstance(scope, dict):
        raise UserFacingError("测试点缺少材料整理或测试范围分析")
    return material, scope


def _build_functional_case_names_body(*, source_text: str, analysis_json: str) -> str:
    """测试点生成同时接收已审核材料及结构化分析，支持独立阶段恢复。"""

    return "\n\n".join(
        [
            "【需求材料】",
            source_text.strip(),
            "【需求分析结果 JSON】",
            analysis_json.strip(),
            "【输入版本】以上两份产物由平台在当前任务中配套冻结，测试范围分析基于该材料版本。",
        ]
    )


def _build_functional_relation_body(
    *,
    material_json: str,
    cases_json: str,
) -> str:
    """用冻结的材料整理结果和完整用例构造图谱输入。"""

    return (
        f"【材料整理结果 JSON】\n\n{material_json.strip()}"
        f"\n\n【完整测试用例 JSON】\n\n{cases_json.strip()}"
    )


POINT_RULE_FILES = (
    "SKILL.md",
    "prompts/test-point-design.md",
    "prompts/test-point-self-review.md",
    "references/input-fields.md",
    "references/classification.md",
    "references/design-method.md",
    "references/decision-examples.md",
)
PARALLEL_RULE_FILE = "references/parallel-generation.md"


def _point_rules(directory: Path, parallel: bool) -> tuple[str, str] | None:
    """Load one immutable rule set per run, retaining local loading for partial skills."""
    try:
        core = [(directory / name).read_text(encoding="utf-8") for name in POINT_RULE_FILES]
        group = (directory / PARALLEL_RULE_FILE).read_text(encoding="utf-8") if parallel else ""
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError):
        return None
    if not all(text.strip() for text in core) or (parallel and not group.strip()):
        return None
    instruction = "平台已提供完整规则与输入，并负责校验。直接返回 JSON，不调用工具或读写文件。"
    return "\n\n".join([instruction, *core]), group


def _no_tool_options(factory: Callable[..., Any]) -> dict[str, Any]:
    try:
        inspect.signature(factory).bind_partial(tools=())
    except (TypeError, ValueError):
        return {}
    return {"tools": ()}


async def _run_traceable_phase(
    *, factory, bot, config_path, workspace, session_key, prompt, phase, media_args, inline=False
):
    phase_session = session_key if phase == "generate" else f"{session_key}:{phase}"
    options = (
        _no_tool_options(factory) if inline and phase.startswith(("draft-", "correct-")) else {}
    )
    if inline and phase.startswith("correct-"):
        async with factory(config_path=config_path, workspace=workspace, **options) as reviser:
            return await reviser.run(prompt, session_key=phase_session, **media_args)
    if phase.startswith("draft-"):
        _, dispatch, index = phase.split("-")
        with module_dispatch(workspace, f"points-{dispatch}-{index}") as directory:
            child_workspace = prepare_module_workspace(
                directory, int(index), copy_skills=not inline
            )
            async with factory(
                config_path=config_path, workspace=child_workspace, **options
            ) as child:
                return await child.run(prompt, session_key=phase_session, **media_args)
    if phase.startswith("audit-"):
        # Agent contexts serialize their own calls; separate contexts permit independent reviews.
        async with factory(config_path=config_path, workspace=workspace) as reviewer:
            delegated_run = getattr(reviewer, "run_with_subagents", None)
            if callable(delegated_run):
                if media_args:
                    prompt += "\n\n子 Agent 不接收图片；请由主 Agent 直接核对图片信息。"
                return await delegated_run(
                    prompt,
                    session_key=phase_session,
                    delegation_kind="test_point_review",
                    **media_args,
                )
            return await reviewer.run(prompt, session_key=phase_session, **media_args)
    delegated_run = getattr(bot, "run_with_subagents", None)
    if phase == "generate" and callable(delegated_run):
        if media_args:
            prompt += "\n\n子 Agent 不接收图片；请由主 Agent 直接核对图片信息。"
        return await delegated_run(prompt, session_key=phase_session, **media_args)
    return await bot.run(prompt, session_key=phase_session, **media_args)


async def run_functional_skill_step(
    *,
    input_text: str,
    session_key: str,
    skill_name: str,
    config_path: str | None = None,
    workspace: str | None = None,
    extra_instruction: str = "",
    expected_case_ids: list[str] | None = None,
    is_revision: bool = False,
    media: list[str] | None = None,
    point_revision: PointRevision | None = None,
    previous_points: list[dict] | None = None,
    from_config: Callable[..., Any] | None = None,
) -> str:
    """执行单步 skill。"""

    factory = from_config or create_agent

    message = build_skill_message(
        skill_name=skill_name,
        body_text=input_text,
        extra_instruction=extra_instruction,
    )
    media_args = {"media": media} if media else {}
    async with factory(config_path=config_path, workspace=workspace) as bot:
        stage = {
            SCOPE_SKILL: "requirement_analysis",
            TEST_POINTS_SKILL: "case_names",
            CASE_RELATIONS_SKILL: "relation_analysis",
        }.get(skill_name)
        if stage is None:
            return (await bot.run(message, session_key=session_key, **media_args)).content
        if stage == "case_names":
            material, scope = _traceable_inputs(input_text)
            projected = with_decisions(generation_material(material))
            if projected is not material:
                decoder = json.JSONDecoder()
                original = input_text.split("【需求材料】", 1)[1].lstrip()
                _, end = decoder.raw_decode(original)
                message = message.replace(
                    original[:end], json.dumps(projected, ensure_ascii=False), 1
                )
            if not workspace:
                raise UserFacingError("测试点生成缺少工作目录")
            parallel = not is_revision and point_revision is None
            point_rules = await asyncio.to_thread(
                _point_rules,
                Path(workspace) / "skills" / skill_name,
                parallel and len(scope.get("testObjects", [])) >= 2,
            )
            if is_revision and "【当前阶段产物】" not in input_text:
                message += "\n【上轮测试点，保留未要求变更的断言和排除理由】" + json.dumps(
                    previous_points or [], ensure_ascii=False
                )
            return await generate_traceable_points(
                generation_input=message,
                parallel_draft=parallel,
                point_rules=point_rules,
                point_revision=point_revision,
                skill_name=skill_name,
                material=projected,
                scope=scope,
                workspace=workspace,
                autonomous_review=callable(getattr(bot, "run_with_subagents", None)),
                generate=lambda prompt, phase: _run_traceable_phase(
                    factory=factory,
                    bot=bot,
                    config_path=config_path,
                    workspace=workspace,
                    session_key=session_key,
                    prompt=prompt,
                    phase=phase,
                    media_args=media_args,
                    inline=point_rules is not None,
                ),
            )
        analysis_material = (
            _analysis_material(input_text) if stage == "requirement_analysis" else None
        )
        output = await generate_validated(
            stage=stage,
            defer_closure=analysis_material is not None,
            inputs=message,
            material=analysis_material,
            generate=lambda prompt: bot.run(prompt, session_key=session_key, **media_args),
            expected_case_ids=expected_case_ids,
        )
        if analysis_material is None:
            return output
        scope = json.loads(output)
        gaps = block_gaps(scope, analysis_material)
        if not gaps:
            return output
        blocks = [
            {"id": b["id"], "text": b.get("content", b.get("text", ""))}
            for b in analysis_material["materialBlocks"]
            if b["id"] in gaps
        ]
        targets = {
            name: [
                {k: v for k, v in row.items() if k in ("id", "name", "description", "question")}
                for row in scope[name]
            ]
            for name in ("testObjects", "risks", "openQuestions")
        }
        covered = {
            key
            for name in (*targets, "impactAreas")
            for row in scope[name]
            for key in row["sourceBlockIds"]
        }
        prompt = (
            "仅核销下列材料块。重叠块保留已有关联并撤销排除。遗漏块用 assignments 关联已有目标，或新增对象、风险、问题，或给出不可测试原因。"
            + json.dumps(
                dict(blocks=blocks, overlap=sorted(gaps & covered), targets=targets),
                ensure_ascii=False,
            )
        )
        patch = json.loads(
            await generate_validated(
                stage="scope_reconciliation",
                inputs=prompt,
                max_repairs=0,
                generate=lambda text: bot.run(text, session_key=session_key + ":reconcile"),
            )
        )
        scope["nonTestableBlocks"] = [
            r for r in scope["nonTestableBlocks"] if r["blockId"] not in gaps
        ]
        for name in targets:
            for row in patch.get(name, []):
                if not row["sourceBlockIds"] or not set(row["sourceBlockIds"]) <= gaps:
                    raise OutputValidationError("增量分析超出核销范围")
                scope[name].append(row)
        for row in patch["assignments"]:
            target = next((r for r in scope[row["collection"]] if r["id"] == row["targetId"]), None)
            if target is None or row["blockId"] not in gaps:
                raise OutputValidationError("增量分析引用无效")
            if row["blockId"] not in target["sourceBlockIds"]:
                target["sourceBlockIds"].append(row["blockId"])
        scope["nonTestableBlocks"].extend(patch["nonTestableBlocks"])
        try:
            return validate_output(stage, json.dumps(scope), material=analysis_material)
        except ValueError as exc:
            raise OutputValidationError("增量分析后材料块未完整核销") from exc
