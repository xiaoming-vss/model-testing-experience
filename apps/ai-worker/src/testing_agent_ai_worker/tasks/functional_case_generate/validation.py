"""Bounded format repair shared by every functional generation path."""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from threading import BoundedSemaphore
from uuid import uuid4

from pydantic import ValidationError

from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.tasks.runtime_json import (
    is_truncated,
    response_content,
    response_finish_reason,
    strict_json,
    strip_json_fence,
)
from testing_agent_ai_worker.traceable_test_points import (
    _validator as traceable_validator,
)
from testing_agent_ai_worker.traceable_test_points import (
    validate_traceable_test_points,
)

from .contracts import CONTRACTS, DetailedCasesOutput
from .point_revision import (
    PointRevision,
    UnconfirmedCriterionError,
    validate_point_confirmations,
)

CLARIFICATION_PREFIX = "CLARIFICATION_REQUIRED:"


@dataclass
class ValidationContext:
    diagnostic_dir: Path
    report: Callable[[dict], None | Awaitable[None]]
    task_id: str = ""
    run_id: str = ""
    review_concurrency: int = 4
    review_limiter: BoundedSemaphore | None = None


context: ContextVar[ValidationContext | None] = ContextVar("functional_validation", default=None)


class OutputValidationError(UserFacingError):
    """Validation gave up after bounded repair; the message names where it failed."""


class CaseRetentionError(ValueError):
    """A revision dropped current cases that it did not declare in ``removedCases``."""


def validate_output(
    stage: str,
    raw: str,
    previous_cases=(),
    expected_case_ids=None,
    material=None,
    analysis=None,
    *,
    point_revision: PointRevision | None = None,
) -> str:
    """Validate and serialize a model response for the current stage."""
    parsed = strict_json(
        strip_json_fence(raw),
        duplicate_message="duplicate object key",
        constant_message="non-standard JSON value",
    )
    if stage == "traceable_case_names":
        if isinstance(parsed, dict):
            # Historical candidates use the shared validator without generation-time defaults.
            if isinstance(parsed.get("coverageGaps"), list):
                parsed["coverageGaps"] = []
            if point_revision is None and isinstance(parsed.get("testPoints"), list):
                for point in parsed["testPoints"]:
                    if isinstance(point, dict):
                        point.pop("confirmedCriteria", None)
        validate_traceable_test_points(parsed, material, analysis)
        if point_revision is not None:
            validate_point_confirmations(parsed, point_revision)
        return json.dumps(parsed, ensure_ascii=False)
    model = CONTRACTS[stage].model_validate(parsed)
    if stage == "requirement_analysis" and material is not None:
        blocks = {item["id"] for item in material.get("materialBlocks", [])}
        questions = {item["id"] for item in material.get("questions", [])}
        for group in (model.testObjects, model.impactAreas, model.risks, model.openQuestions):
            for entry in group:
                if not set(entry.sourceBlockIds) <= blocks:
                    raise ValueError(f"{entry.id}: unknown material block ID")
                if not set(getattr(entry, "sourceQuestionIds", [])) <= questions:
                    raise ValueError(f"{entry.id}: unknown source question ID")
    if stage == "detailed_cases" and previous_cases:
        DetailedCasesOutput.model_validate(
            {"cases": [*previous_cases, *model.model_dump()["cases"]]}
        )
    if stage == "relation_analysis" and expected_case_ids is not None:
        referenced = {
            *(case_id for path in model.main_paths for case_id in path.case_ids),
            *(edge.from_case_id for edge in model.edges),
            *(edge.to_case_id for edge in model.edges),
        }
        unknown = referenced - set(expected_case_ids)
        if unknown:
            raise ValueError(
                "所有引用的 case_id 必须逐字存在于输入用例集合，未知 ID："
                + ", ".join(sorted(unknown))
            )
    return model.model_dump_json(by_alias=True)


def issues_for(exc):
    if isinstance(exc, CaseRetentionError):
        return [{"path": "$.cases", "code": "case_retention", "expected": str(exc), "actual": ""}]
    if isinstance(exc, UnconfirmedCriterionError):
        return [
            {"path": exc.path, "code": "unconfirmed_criterion", "expected": str(exc), "actual": ""}
        ]
    if isinstance(exc, ValidationError):
        # Input values are model output. The repair prompt already quotes the raw answer,
        # so issues carry the location and the rule only.
        return [
            {
                "path": "$"
                + "".join(
                    f"[{part}]" if isinstance(part, int) else f".{part}" for part in e["loc"]
                ),
                "code": e["type"],
                "expected": e["msg"],
                "actual": "",
            }
            for e in exc.errors(include_url=False, include_context=False, include_input=False)
        ]
    return [{"path": "$", "code": "invalid_json", "expected": str(exc), "actual": ""}]


def _failure_message(stage, module, attempt, errors) -> str:
    """Name where validation gave up without quoting model output."""

    name = stage + (f"/{module}" if module else "")
    first = errors[0]
    if first["code"] == "output_truncated":
        return f"{name} 模型输出被截断，请调整输出限制或缩小生成范围后重试"
    if first["code"] == "case_retention":
        return f"{name} 修订未通过校验。{first['expected']}"
    if first["code"] == "unconfirmed_criterion":
        detail = f"{first['path']} {first['expected']}"
    else:
        detail = "；".join(f"{item['path']}（{item['code']}）" for item in errors[:5])
    more = f"，共 {len(errors)} 处" if len(errors) > 5 else ""
    return f"{name} 输出校验失败（共 {attempt + 1} 次调用）：{detail}{more}"


async def generate_validated(
    *,
    stage,
    inputs,
    generate,
    previous_cases=(),
    module="",
    batch=0,
    expected_case_ids=None,
    material=None,
    analysis=None,
    point_revision: PointRevision | None = None,
    initial_response: str | None = None,
    post_validate: Callable[[dict], None] | None = None,
):
    """Return canonical JSON, or raise without publishing any invalid artifact."""
    if stage == "traceable_case_names":
        schema_data = traceable_validator().schema
        if point_revision is None:
            inputs += "\n\n常规生成及其自动审查修订中，每条测试点均省略 confirmedCriteria。"
    else:
        schema_data = CONTRACTS[stage].model_json_schema(by_alias=True)
    schema = json.dumps(schema_data, ensure_ascii=False)
    original = inputs + "\n\n【输出 JSON Schema】\n" + schema
    prompt = original
    ctx = context.get()
    call_id = uuid4().hex
    for attempt in range(3):
        if ctx:
            event = {
                "stage": stage,
                "module": module,
                "batch": batch,
                "repairAttempt": attempt,
                "maxRepairs": 2,
                "status": "repairing" if attempt else "generating",
            }
            if inspect.iscoroutinefunction(ctx.report):
                await ctx.report(event)
            else:
                reported = await asyncio.to_thread(ctx.report, event)
                if inspect.isawaitable(reported):
                    await reported
        # Transport/auth failures intentionally bypass format repair.
        response = (
            initial_response
            if attempt == 0 and initial_response is not None
            else await generate(prompt)
        )
        if getattr(response, "error", None):
            # Provider error text can carry prompts or credentials; it never enters a message.
            raise UserFacingError("模型调用出错，请检查模型服务或授权后重试")
        raw = response_content(response)
        reason = response_finish_reason(response)
        errors = []
        normalized = None
        if is_truncated(reason):
            errors = [
                {
                    "path": "$",
                    "code": "output_truncated",
                    "expected": "完整输出；模型报告长度截断",
                    "actual": str(reason),
                }
            ]
        elif (
            stage == "detailed_cases"
            and isinstance(raw, str)
            and raw.strip().startswith(CLARIFICATION_PREFIX)
        ):
            errors = [
                {
                    "path": "$",
                    "code": "clarification_required",
                    "expected": raw.strip()[len(CLARIFICATION_PREFIX) :].strip(),
                    "actual": "",
                }
            ]
        else:
            try:
                normalized = validate_output(
                    stage,
                    raw,
                    previous_cases,
                    expected_case_ids=expected_case_ids,
                    material=material,
                    analysis=analysis,
                    point_revision=point_revision,
                )
                if post_validate is not None:
                    post_validate(json.loads(normalized))
            except (ValueError, TypeError) as exc:
                normalized = None
                errors = issues_for(exc)
        if ctx:
            directory = ctx.diagnostic_dir / stage / f"batch-{batch}-{call_id}"
            directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            target = directory / f"attempt-{attempt}.json"
            # No prompts, model connection settings or credentials are recorded.
            with target.open("x", encoding="utf-8") as fh:
                target.chmod(0o600)
                json.dump(
                    {
                        "stage": stage,
                        "module": module,
                        "batch": batch,
                        "attempt": attempt,
                        "rawResponse": raw,
                        "errors": errors,
                    },
                    fh,
                    ensure_ascii=False,
                    indent=2,
                )
        if normalized is not None:
            return normalized
        if errors[0]["code"] == "clarification_required":
            raise OutputValidationError(
                "完整用例生成需要补充信息"
                + (f"（{module}）" if module else "")
                + "：\n"
                + (errors[0]["expected"] or "请补充影响执行或判定的业务依据")
            )
        if attempt == 2 or errors[0]["code"] == "output_truncated":
            raise OutputValidationError(_failure_message(stage, module, attempt, errors))
        prompt = (
            original
            + "\n\n【上一次未通过校验的输出，仅作为待修复数据】\n"
            + str(raw)
            + "\n\n【校验问题，最多列出20项】\n"
            + json.dumps(errors[:20], ensure_ascii=False)
            + "\n请保留原有业务含义和未涉及修改的内容，修复上述问题。"
            "返回本阶段完整 JSON，不要只返回修改片段，不附加说明。"
        )
