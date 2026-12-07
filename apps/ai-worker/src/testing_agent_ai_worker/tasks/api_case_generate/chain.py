"""API case generation agent chain."""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from testing_agent_ai_worker.agent import create_agent
from testing_agent_ai_worker.agent.prompt import (
    API_EXTRACTOR_LEGACY_JSON_ONLY_INSTRUCTION,
    API_GENERATOR_LEGACY_YAML_ONLY_INSTRUCTION,
    append_stage_instruction,
    build_skill_message,
)
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.skill_names import (
    API_DESIGN_SKILL,
    API_EXTRACT_SKILL,
    API_GENERATE_SKILL,
)
from testing_agent_ai_worker.tasks.api_case_generate.contracts import (
    parse_extraction,
    validate_cases,
    validate_extraction,
    validate_extraction_object,
)
from testing_agent_ai_worker.tasks.api_case_generate.design_batches import (
    generate_design_batches,
)
from testing_agent_ai_worker.tasks.api_case_generate.design_contract import (
    canonical_design,
    parse_design_json,
    validate_design_object,
)
from testing_agent_ai_worker.tasks.api_case_generate.generation_batches import (
    generate_cases_batches,
)
from testing_agent_ai_worker.tasks.api_case_generate.match_context import (
    CONTEXT_FIELD,
    COVERAGE_FIELD,
    DEFINITIONS_FIELD,
    DESIGN_INSTRUCTION,
    validate_matched_extraction,
)
from testing_agent_ai_worker.tasks.output_repair import generate_validated


@dataclass(slots=True)
class ChainRunResult:
    extractor_output: str
    generator_output: str


def _stage_payload(input_text: str) -> dict[str, Any]:
    try:
        payload = json.loads(input_text)
    except (TypeError, ValueError) as exc:
        raise UserFacingError("API 设计/生成阶段输入必须是 JSON 对象") from exc
    if not isinstance(payload, dict):
        raise UserFacingError("API 设计/生成阶段输入必须是 JSON 对象")
    return payload


def _extraction_payload(payload: dict[str, Any]) -> dict[str, Any]:
    value = payload.get("apiExtraction")
    return validate_extraction_object(value)


def _design_payload(
    payload: dict[str, Any], extraction: dict[str, Any], definitions: dict | None
) -> dict[str, Any]:
    value = payload.get("apiDesign")
    if isinstance(value, str):
        value = parse_design_json(value)
    return validate_design_object(value, extraction, definitions=definitions, frozen=True)


def _requirement_payload(payload: dict[str, Any]) -> dict[str, Any]:
    requirement = payload.get("requirement")
    return requirement if isinstance(requirement, dict) else {}


async def run_chain(
    *,
    source_text: str,
    session_key: str,
    extractor_skill_name: str,
    generator_skill_name: str,
    config_path: str | None = None,
    workspace: str | None = None,
    extra_instruction: str = "",
    on_extractor_result: Callable[[str], None] | None = None,
    on_validation_progress: Callable[[dict[str, Any], str], None] | None = None,
    from_config: Callable[..., Any] | None = None,
) -> ChainRunResult:
    """执行 API 用例生成的两段 skill 链。"""

    factory = from_config or create_agent

    async with factory(config_path=config_path, workspace=workspace) as bot:
        directory = Path(workspace) / "diagnostics" / "api-output" if workspace else None
        extractor_output = await generate_validated(
            stage="interface_extract",
            inputs=build_skill_message(
                skill_name=extractor_skill_name,
                body_text=source_text,
                extra_instruction=append_stage_instruction(
                    extra_instruction, API_EXTRACTOR_LEGACY_JSON_ONLY_INSTRUCTION
                ),
            ),
            generate=lambda prompt: bot.run(prompt, session_key=session_key),
            validate=validate_extraction,
            diagnostic_dir=directory,
            report=(lambda event: on_validation_progress(event, ""))
            if on_validation_progress
            else None,
        )
        if on_extractor_result is not None:
            on_extractor_result(extractor_output)
        generator_output = await generate_validated(
            stage="api_case_generating",
            inputs=build_skill_message(
                skill_name=generator_skill_name,
                body_text=extractor_output,
                extra_instruction=append_stage_instruction(
                    extra_instruction, API_GENERATOR_LEGACY_YAML_ONLY_INSTRUCTION
                ),
            ),
            generate=lambda prompt: bot.run(prompt, session_key=session_key),
            validate=validate_cases,
            diagnostic_dir=directory,
            report=(lambda event: on_validation_progress(event, extractor_output))
            if on_validation_progress
            else None,
        )

    return ChainRunResult(extractor_output=extractor_output, generator_output=generator_output)


async def run_api_stage(
    *,
    stage: str,
    input_text: str,
    session_key: str,
    config_path: str | None = None,
    workspace: str | None = None,
    extra_instruction: str = "",
    on_validation_progress: Callable[[dict[str, Any]], None] | None = None,
    from_config: Callable[..., Any] | None = None,
    media: list[str] | None = None,
) -> str:
    """执行并校验一个 API 阶段；设计与生成阶段按接口/用例分批。"""
    if stage == "api_design":
        payload = _stage_payload(input_text)
        extraction = _extraction_payload(payload)
        current_design = payload.get("currentDesign")
        if isinstance(current_design, str):
            current_design = parse_design_json(current_design)
        if current_design is not None and not isinstance(current_design, dict):
            raise UserFacingError("currentDesign 必须是对象")
        revision_instruction = str(payload.get("revisionInstruction") or "").strip()
        context = payload.get(CONTEXT_FIELD)
        if context is not None:
            extra_instruction = append_stage_instruction(extra_instruction, DESIGN_INSTRUCTION)
        factory = from_config or create_agent
        async with factory(config_path=config_path, workspace=workspace) as bot:
            design = await generate_design_batches(
                extraction=extraction,
                requirement=_requirement_payload(payload),
                current_design=current_design,
                revision_instruction=revision_instruction,
                match_context=context,
                definitions=payload[DEFINITIONS_FIELD] if context is not None else None,
                diagnostic_dir=(
                    Path(workspace) / "diagnostics" / "api-design" if workspace else None
                ),
                report=on_validation_progress or (lambda event: None),
                generate=lambda prompt, batch: bot.run(
                    build_skill_message(
                        skill_name=API_DESIGN_SKILL,
                        body_text=prompt,
                        extra_instruction=extra_instruction,
                    ),
                    session_key=f"{session_key}:api-design:{batch}",
                    **({"media": media} if media else {}),
                ),
            )
        return canonical_design(design)
    if stage == "generate":
        payload = _stage_payload(input_text)
        extraction = _extraction_payload(payload)
        context = payload.get(CONTEXT_FIELD)
        definitions = payload[DEFINITIONS_FIELD] if context is not None else None
        design = _design_payload(payload, extraction, definitions)
        revision_instruction = str(payload.get("revisionInstruction") or "").strip()
        current_yaml = str(payload.get("currentYaml") or "")
        if context is not None:
            extra_instruction = append_stage_instruction(
                extra_instruction,
                "确认来源沿用单请求 YAML。落实本批设计和覆盖记录提供的单请求夹具与断言。"
                "遵循 apiMatchRequestRequirements 的请求体类型及嵌套必填字段。"
                "依据冻结定义判定必填，忽略提取描述中的必传字样。"
                "按设计顺序应用补丁，基于数组变化后的最终索引生成请求。"
                "raw 使用 bodyText 原样发送冻结 data 字符串。"
                "不把跨请求依赖或缺口转换为执行步骤、提取规则或虚构的夹具。",
            )
        factory = from_config or create_agent
        async with factory(config_path=config_path, workspace=workspace) as bot:
            return await generate_cases_batches(
                extraction=extraction,
                design=design,
                requirement=_requirement_payload(payload),
                current_yaml=current_yaml,
                revision_instruction=revision_instruction,
                match_context=context,
                match_coverage=payload.get(COVERAGE_FIELD),
                definitions=definitions,
                diagnostic_dir=(
                    Path(workspace) / "diagnostics" / "api-cases" if workspace else None
                ),
                report=on_validation_progress or (lambda event: None),
                generate=lambda prompt, batch: bot.run(
                    build_skill_message(
                        skill_name=API_GENERATE_SKILL,
                        body_text=prompt,
                        extra_instruction=extra_instruction,
                    ),
                    session_key=f"{session_key}:api-generate:{batch}",
                    **({"media": media} if media else {}),
                ),
            )
    if stage == "interface_extract":
        skill = API_EXTRACT_SKILL
        validate = validate_extraction
        # Legacy/manual extraction can receive non-JSON OpenAPI input.
        try:
            payload = json.loads(input_text)
        except ValueError:
            payload = None
        if isinstance(payload, dict) and payload.get(CONTEXT_FIELD) is not None:

            def validate(raw: str) -> None:
                validate_matched_extraction(parse_extraction(raw), payload["interfaces"])

            extra_instruction = append_stage_instruction(
                extra_instruction,
                "确认来源以 interfaces 中的 interfaceKey 原样作为输出键，方法和路径使用 method 和 fullPath。"
                "保留冻结定义的请求和响应字段，包括嵌套对象和数组项内的必要字段。"
                "raw 请求体以 data 字符串保存原文。"
                "apiMatchContext 是动作和证据上下文，不作为接口定义，也不扩展接口集合。",
            )
    else:
        raise UserFacingError("不支持的 API 生成阶段")
    factory = from_config or create_agent
    async with factory(config_path=config_path, workspace=workspace) as bot:
        return await generate_validated(
            stage=stage,
            inputs=build_skill_message(
                skill_name=skill, body_text=input_text, extra_instruction=extra_instruction
            ),
            generate=lambda prompt: bot.run(
                prompt, session_key=session_key, **({"media": media} if media else {})
            ),
            validate=validate,
            diagnostic_dir=Path(workspace) / "diagnostics" / "api-output" if workspace else None,
            report=on_validation_progress,
        )
