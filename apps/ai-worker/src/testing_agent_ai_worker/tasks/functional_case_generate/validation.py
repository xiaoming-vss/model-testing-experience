"""Bounded format repair shared by every functional generation path."""

from __future__ import annotations

import asyncio
import inspect
import json
import re
import time
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from threading import BoundedSemaphore
from typing import Any
from uuid import uuid4

from pydantic import ValidationError

from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.tasks.output_repair import (
    MAX_REPAIRS,
    OutputProblem,
    model_validation_issues,
    repair_output,
)
from testing_agent_ai_worker.tasks.retention import diagnostic_run
from testing_agent_ai_worker.tasks.runtime_json import (
    ModelContractError,
    StrictJsonError,
    strict_json,
    strip_json_fence,
)
from testing_agent_ai_worker.traceable_test_points import (
    TraceableTestPointsError,
    validate_traceable_test_points,
)
from testing_agent_ai_worker.traceable_test_points import (
    _validator as traceable_validator,
)

from .batch_checkpoint import BatchCheckpoint
from .contracts import CONTRACTS, DetailedCasesOutput
from .point_revision import PointRevision, retain_point_confirmations

CLARIFICATION_PREFIX = "CLARIFICATION_REQUIRED:"


@dataclass
class ValidationContext:
    diagnostic_dir: Path
    report: Callable[[dict], None | Awaitable[None]]
    task_id: str = ""
    run_id: str = ""
    point_draft_concurrency: int = 4
    detailed_case_concurrency: int = 4
    review_draft: dict | None = None
    review_concurrency: int = 4
    review_limiter: BoundedSemaphore | None = None
    checkpoint: BatchCheckpoint | None = None
    progress_sequence: int = 0
    pending_points: dict[str, dict] = field(default_factory=dict)
    budgets: dict[str, BatchBudget] = field(default_factory=dict)


context: ContextVar[ValidationContext | None] = ContextVar("functional_validation", default=None)


class OutputValidationError(UserFacingError):
    """Validation gave up after bounded repair; the message names where it failed."""


class ClarificationRequired(OutputValidationError):
    """The writer explicitly could not determine a business expectation."""


class OutputTruncated(OutputValidationError):
    """The backend explicitly signalled its output limit."""


class UnassignedTargets(OutputValidationError):
    """A complete response could not be assigned to any requested target."""


@dataclass
class BatchBudget:
    """Limit requests across all descendants, including format repairs and target patches."""

    remaining: int = 31
    started: float | None = None

    def charge(self, stage: str) -> None:
        now = time.monotonic()
        if self.started is None:
            self.started = now
        if self.remaining <= 0 or now - self.started >= 1800:
            raise OutputValidationError(f"{stage} 批次已达到恢复上限，请缩小生成范围")
        self.remaining -= 1


batch_budget: ContextVar[BatchBudget | None] = ContextVar("functional_batch_budget", default=None)


class CaseRetentionError(ValueError):
    """A revision dropped current cases that it did not declare in ``removedCases``."""


def validate_traceable_points(
    value: Any,
    material: dict[str, Any] | None = None,
    analysis: dict[str, Any] | None = None,
) -> None:
    """Validate traceable test points and translate contract errors to ``ModelContractError``."""
    try:
        validate_traceable_test_points(value, material, analysis)
    except TraceableTestPointsError as exc:
        raise ModelContractError(str(exc)) from exc


def _single_json_block(raw: str) -> str:
    """Only an unambiguous fenced object can bypass a formatting round trip."""
    if raw.count("```") != 2 or CLARIFICATION_PREFIX in raw:
        return raw
    before, block, after = raw.split("```")
    if any(c in before + after for c in "{}[]"):
        return raw
    match = re.fullmatch(r"json[ \t]*\r?\n(.*)\n[ \t]*", block, re.DOTALL)
    return match[1].strip() if match else raw


def block_gaps(scope: dict, material: dict) -> set[str]:
    blocks = {b["id"] for b in material["materialBlocks"]}
    covered = {
        key
        for group in ("testObjects", "impactAreas", "risks", "openQuestions")
        for row in scope[group]
        for key in row["sourceBlockIds"]
    }
    ignored = {row["blockId"] for row in scope["nonTestableBlocks"]}
    if len(ignored) != len(scope["nonTestableBlocks"]) or not ignored <= blocks:
        raise ModelContractError("nonTestableBlocks contains duplicate or unknown IDs")
    return (blocks - covered - ignored) | (covered & ignored)


def validate_output(
    stage: str,
    raw: str,
    previous_cases=(),
    expected_case_ids=None,
    material=None,
    analysis=None,
    *,
    defer_closure: bool = False,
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
            if point_revision is None and isinstance(parsed.get("testPoints"), list):
                for point in parsed["testPoints"]:
                    if isinstance(point, dict):
                        point.pop("confirmedCriteria", None)
        if point_revision is not None:
            validate_traceable_points(parsed)
            retain_point_confirmations(parsed, point_revision)
        validate_traceable_points(parsed, material, analysis)
        return json.dumps(parsed, ensure_ascii=False)
    model = CONTRACTS[stage].model_validate(parsed)
    if stage == "requirement_analysis" and material is not None:
        blocks = {item["id"] for item in material.get("materialBlocks", [])}
        questions = {item["id"] for item in material.get("questions", [])}
        for group in (model.testObjects, model.impactAreas, model.risks, model.openQuestions):
            for entry in group:
                if not set(entry.sourceBlockIds) <= blocks:
                    raise ModelContractError("sourceBlockIds contains an unknown material block ID")
                if not set(getattr(entry, "sourceQuestionIds", [])) <= questions:
                    raise ModelContractError(
                        "sourceQuestionIds contains an unknown source question ID"
                    )
        if block_gaps(parsed, material) and not defer_closure:
            raise ModelContractError("材料块存在遗漏或同时被引用和排除")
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
            raise ModelContractError("发现未知 ID，所有引用的 case_id 必须逐字存在于输入用例集合")
    return model.model_dump_json(by_alias=True)


def issues_for(exc):
    if isinstance(exc, CaseRetentionError):
        return [{"path": "$.cases", "code": "case_retention", "expected": str(exc), "actual": ""}]
    if isinstance(exc, ValidationError):
        return model_validation_issues(exc)
    expected = (
        str(exc)
        if isinstance(exc, (ModelContractError, UserFacingError))
        else "字段必须符合产物契约"
    )
    code = (
        "invalid_json"
        if isinstance(exc, (StrictJsonError, json.JSONDecodeError))
        else "invalid_contract"
    )
    return [{"path": "$", "code": code, "expected": expected, "actual": ""}]


def _failure_message(stage, module, attempt, errors) -> str:
    """Name where validation gave up without quoting model output."""

    name = stage + (f"/{module}" if module else "")
    first = errors[0]
    if first["code"] == "output_truncated":
        return f"{name} 模型输出被截断，请调整输出限制或缩小生成范围后重试"
    if first["code"] == "case_retention":
        return f"{name} 修订未通过校验。{first['expected']}"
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
    defer_closure: bool = False,
    initial_response: str | None = None,
    post_validate: Callable[[dict], None] | None = None,
    recover_invalid: Callable[[str], Awaitable[str | None]] | None = None,
    allow_fenced_object: bool = False,
    format_repair_only: bool = False,
    max_repairs: int = MAX_REPAIRS,
    repair_instruction: str | None = None,
    audit_ids: list[str] | None = None,
) -> str:
    """Return canonical JSON, or raise without publishing any invalid artifact."""
    if stage == "traceable_case_names":
        schema_data = traceable_validator().schema
        generation_parameters = {
            "reviewOwner": "platform",
            "allowConfirmedCriteria": point_revision is not None,
        }
        inputs += "\n\n【平台生成参数】\n" + json.dumps(generation_parameters)
    else:
        schema_data = CONTRACTS[stage].model_json_schema(by_alias=True)
    if audit_ids is not None:
        if stage != "target_audit" or not audit_ids:
            raise ValueError("审核编号只适用于非空目标审核批次")
        fields = schema_data["properties"]
        fields["verified"]["uniqueItems"] = True
        fields["verified"]["items"]["enum"] = audit_ids
        fields["gaps"]["propertyNames"] = {"enum": audit_ids}
    schema = json.dumps(schema_data, ensure_ascii=False)
    original = inputs + "\n\n【输出 JSON Schema】\n" + schema
    ctx = context.get()

    async def report(attempt: int) -> None:
        if ctx is None:
            return
        reported_stage = stage
        if stage in {
            "case_review",
            "case_planning",
            "shared_observations",
            "supplemental_split",
            "retention_review",
            "evidence_review",
            "target_audit",
            "target_dispute",
        }:
            reported_stage = "detailed_cases"
        elif stage == "scope_reconciliation":
            reported_stage = "requirement_analysis"
        event = {
            "stage": reported_stage,
            "module": module,
            "batch": batch,
            "repairAttempt": attempt,
            "maxRepairs": max_repairs,
            "status": "repairing" if attempt else "generating",
        }
        if inspect.iscoroutinefunction(ctx.report):
            await ctx.report(event)
        else:
            reported = await asyncio.to_thread(ctx.report, event)
            if inspect.isawaitable(reported):
                await reported

    def check(raw: Any) -> tuple[str, OutputProblem | None]:
        if (
            stage == "detailed_cases"
            and isinstance(raw, str)
            and raw.strip().startswith(CLARIFICATION_PREFIX)
        ):
            # Clarification is a user-facing business reply, separate from rule diagnostics.
            return "", OutputProblem(
                "模型需要补充执行或判定依据",
                code="clarification_required",
                terminal=True,
                cause=UserFacingError(raw.strip()[len(CLARIFICATION_PREFIX) :].strip()),
            )
        try:
            if not isinstance(raw, str):
                raise UserFacingError("模型结果必须为文本")
            normalized = validate_output(
                stage,
                raw,
                previous_cases,
                expected_case_ids=expected_case_ids,
                material=material,
                analysis=analysis,
                point_revision=point_revision,
                defer_closure=defer_closure,
            )
            if post_validate is not None:
                post_validate(json.loads(normalized))
        except (ValueError, TypeError) as exc:
            errors = issues_for(exc)
            return "", OutputProblem(
                json.dumps(errors[:20], ensure_ascii=False),
                code=errors[0]["code"],
                diagnostic={"errors": errors[:20]},
            )
        return normalized, None

    def fail(problem: OutputProblem, attempt: int) -> UserFacingError:
        if problem.code == "clarification_required":
            return ClarificationRequired(
                "完整用例生成需要补充信息"
                + (f"（{module}）" if module else "")
                + "：\n"
                + (str(problem.cause) or "请补充影响执行或判定的业务依据")
            )
        errors = problem.diagnostic.get("errors", [{"code": problem.code}])
        error = OutputTruncated if problem.code == "output_truncated" else OutputValidationError
        return error(_failure_message(stage, module, attempt, errors))

    async def check_response(raw: Any) -> tuple[str, OutputProblem | None]:
        if allow_fenced_object and isinstance(raw, str):
            raw = _single_json_block(raw)
        normalized, problem = check(raw)
        if problem and not problem.terminal and recover_invalid and isinstance(raw, str):
            recovered = await recover_invalid(raw)
            if recovered is not None:
                normalized, problem = check(recovered)
                if problem:
                    # Never rewrite already validated targets to fix a failed merge.
                    problem.terminal = True
        if problem and format_repair_only and problem.code != "invalid_json":
            problem.terminal = True
        return normalized, problem

    journal = ctx.checkpoint if ctx else None
    if journal:
        key = journal.reserve([stage, module, batch, original, previous_cases, initial_response])
        cached = await asyncio.to_thread(journal.read, key)
        inherited = cached is None and journal.preparing and key in journal.fallback
        if inherited:
            cached = journal.fallback[key]
        if cached is not None:
            normalized, problem = check(cached)
            if problem is None:
                if inherited:
                    await asyncio.to_thread(journal.write, key, normalized)
                    journal.reused += 1
                journal.remember(key, normalized)
                journal.hits += 1
                return normalized

    def request(prompt: str) -> Any:
        if budget := batch_budget.get():
            budget.charge(stage)
        return generate(prompt)

    directory_context = (
        diagnostic_run(
            ctx.diagnostic_dir / stage / f"batch-{batch}-{uuid4().hex}",
            ctx.diagnostic_dir.absolute(),
        )
        if ctx
        else nullcontext(None)
    )
    with directory_context as directory:
        result = await repair_output(
            stage=stage,
            original=original,
            generate=request,
            validate=check_response,
            max_repairs=max_repairs,
            fail=fail,
            repair_instruction=repair_instruction
            if repair_instruction is not None
            else (
                "请保留原有业务含义和未涉及修改的内容，修复上述问题。"
                "返回本阶段完整 JSON，不要只返回修改片段，不附加说明。"
            ),
            directory=directory,
            report=report,
            initial_response=initial_response,
            error_message="模型调用出错，请检查模型服务或授权后重试",
            issue_header="【校验问题，最多列出20项】",
        )
    if journal:
        await asyncio.to_thread(journal.write, key, result)
        journal.remember(key, result)
    return result
