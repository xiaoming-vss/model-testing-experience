"""API 用例设计分批生成与合并校验。"""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Awaitable, Callable

from testing_agent_ai_worker.agent.base import AgentResult
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.tasks.api_case_generate.design_contract import (
    DESIGN_SCHEMA_VERSION,
    request_coverage,
    validate_design_json,
    validate_design_object,
)
from testing_agent_ai_worker.tasks.api_case_generate.match_context import (
    CONTEXT_FIELD,
    COVERAGE_FIELD,
    COVERAGE_VERSION,
    context_for_interfaces,
    parse_matched_design,
    validate_design_coverage,
)
from testing_agent_ai_worker.tasks.api_case_generate.request_schema import request_requirements
from testing_agent_ai_worker.tasks.output_repair import generate_validated

DESIGN_BATCH_SIZE = 5


def design_interface_batches(interfaces: list[str]) -> list[list[str]]:
    return [
        interfaces[index : index + DESIGN_BATCH_SIZE]
        for index in range(0, len(interfaces), DESIGN_BATCH_SIZE)
    ]


def _batch_payload(
    extraction: dict[str, Any],
    names: list[str],
    *,
    requirement: dict[str, Any],
    index: int,
    total: int,
    current_design: dict[str, Any] | None,
    revision_instruction: str,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "apiExtraction": {name: deepcopy(extraction[name]) for name in names},
        "requirement": deepcopy(requirement),
        "batch": {"index": index, "total": total, "interfaceNames": list(names)},
    }
    if current_design is not None:
        interfaces = current_design.get("interfaces")
        payload["currentDesign"] = {
            "schemaVersion": DESIGN_SCHEMA_VERSION,
            "interfaces": {
                name: deepcopy(interfaces[name])
                for name in names
                if isinstance(interfaces, dict) and name in interfaces
            },
        }
    if revision_instruction:
        payload["revisionInstruction"] = revision_instruction
    return payload


async def generate_design_batches(
    *,
    extraction: dict[str, Any],
    requirement: dict[str, Any],
    current_design: dict[str, Any] | None,
    revision_instruction: str,
    diagnostic_dir: Path | None,
    report: Callable[[dict[str, Any]], None],
    generate: Callable[[str, int], Awaitable[AgentResult]],
    match_context: dict | None = None,
    definitions: dict | None = None,
) -> dict[str, Any]:
    """按接口分批生成设计并合并；任一批失败则整体失败。"""

    names = list(extraction)
    batches = design_interface_batches(names)
    merged: dict[str, Any] = {}
    coverage_rows = []
    for index, batch in enumerate(batches, 1):
        payload = _batch_payload(
            extraction,
            batch,
            requirement=requirement,
            index=index,
            total=len(batches),
            current_design=current_design,
            revision_instruction=revision_instruction,
        )
        metadata = {
            "batchIndex": index,
            "batchCount": len(batches),
            "interfaceNames": list(batch),
            "completedInterfaces": len(merged),
        }

        subset = {name: extraction[name] for name in batch}
        context = (
            context_for_interfaces(match_context, batch) if match_context is not None else None
        )
        batch_definitions = None
        if context is not None:
            payload[CONTEXT_FIELD] = context
            batch_definitions = {name: definitions[name] for name in batch}
            payload["apiMatchRequestRequirements"] = {
                name: request_requirements(item) for name, item in batch_definitions.items()
            }
        else:
            payload["requestCoverage"] = {
                name: request_coverage(baseline) for name, baseline in subset.items()
            }

        def validate(raw: str) -> tuple:
            if context is not None:
                return parse_matched_design(raw, subset, context, batch_definitions)
            return validate_design_json(raw, subset, collect_issues=True), None

        def progress(event: dict[str, Any], metadata: dict[str, Any] = metadata) -> None:
            report({**event, **metadata})

        progress({"stage": "api_design", "status": "generating"})
        try:
            raw = await generate_validated(
                stage="api_design",
                inputs=json.dumps(payload, ensure_ascii=False),
                generate=lambda text, index=index: generate(text, index),
                validate=validate,
                diagnostic_dir=(diagnostic_dir / f"batch-{index:03d}" if diagnostic_dir else None),
                report=progress,
                repair_instruction="按 Skill 的本批校验重试规则交付设计。",
            )
        except ValueError as exc:
            raise UserFacingError(
                f"接口用例设计第 {index}/{len(batches)} 批（接口 {', '.join(batch)}）失败：{exc}"
            ) from exc
        parsed, coverage = validate(raw)
        if coverage is not None:
            coverage_rows.extend(coverage["cases"])
        merged.update(parsed["interfaces"])
        metadata["completedInterfaces"] = len(merged)
        progress(
            {
                "stage": "api_design",
                "status": "validated",
                "batchCaseCount": sum(len(parsed["interfaces"][name]["cases"]) for name in batch),
            }
        )
    result = validate_design_object(
        {"schemaVersion": DESIGN_SCHEMA_VERSION, "interfaces": merged},
        extraction,
        definitions=definitions,
    )
    ordered = {
        "schemaVersion": DESIGN_SCHEMA_VERSION,
        "interfaces": {name: result["interfaces"][name] for name in names},
    }
    report(
        {
            "stage": "api_design",
            "status": "merged",
            "batchCount": len(batches),
            "interfaceCount": len(names),
            "caseCount": sum(len(item["cases"]) for item in ordered["interfaces"].values()),
        }
    )
    if match_context is None:
        return ordered
    return {
        "apiDesign": ordered,
        COVERAGE_FIELD: validate_design_coverage(
            {"schemaVersion": COVERAGE_VERSION, "cases": coverage_rows},
            ordered,
            match_context,
        ),
    }
