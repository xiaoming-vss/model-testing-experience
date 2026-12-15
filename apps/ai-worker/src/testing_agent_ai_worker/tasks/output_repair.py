"""Shared output validation, bounded repair and private diagnostics."""

from __future__ import annotations

import inspect
import json
from collections.abc import Awaitable, Callable
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import uuid4

import yaml
from pydantic import ValidationError

from testing_agent_ai_worker.core.errors import (
    AgentOutputError,
    UserFacingError,
    safe_validation_location,
)
from testing_agent_ai_worker.tasks.retention import diagnostic_run, write_diagnostic
from testing_agent_ai_worker.tasks.runtime_json import (
    ModelContractError,
    is_truncated,
    response_content,
    response_finish_reason,
)

MAX_REPAIRS = 2
REPAIR_DATA_HEADER = "\n\n【上一次未通过校验的输出，仅作为待修复数据】\n"


@dataclass
class OutputProblem:
    detail: str
    code: str = "invalid_output"
    terminal: bool = False
    diagnostic: dict[str, Any] = field(default_factory=dict)
    repair_context: str = ""
    cause: UserFacingError | None = None
    diagnostic_body: str | None = None


async def repair_output[T](
    *,
    stage: str,
    original: str,
    generate: Callable[[str], Any],
    validate: Callable[
        [Any], tuple[T, OutputProblem | None] | Awaitable[tuple[T, OutputProblem | None]]
    ],
    fail: Callable[[OutputProblem, int], UserFacingError],
    repair_instruction: str,
    directory: Path | None,
    report: Callable[[int], Any] | None = None,
    max_repairs: int = MAX_REPAIRS,
    initial_response: Any = None,
    error_message: str = "模型调用失败，请检查模型服务或授权",
    issue_header: str = "【校验问题】",
) -> T:
    """Retry only rejected drafts. An incomplete backend turn ends immediately."""
    prompt = original
    for attempt in range(max_repairs + 1):
        if report is not None:
            reported = report(attempt)
            if inspect.isawaitable(reported):
                await reported
        raw = None
        truncated = False
        try:
            response = (
                initial_response
                if attempt == 0 and initial_response is not None
                else generate(prompt)
            )
            if inspect.isawaitable(response):
                response = await response
            if getattr(response, "error", None):
                raise UserFacingError(error_message)
            raw = response_content(response)
            truncated = is_truncated(response_finish_reason(response))
        except AgentOutputError as exc:
            if not is_truncated(exc.reason):
                raise
            truncated = True
        problem: OutputProblem | None
        if truncated:
            problem = OutputProblem(
                "模型报告输出长度截断，请调整输出限制或缩小生成范围",
                code="output_truncated",
                terminal=True,
            )
        else:
            checked = validate(raw)
            if inspect.isawaitable(checked):
                checked = await checked
            value, problem = checked
            if problem is None:
                return value
        if directory is not None:
            write_diagnostic(
                directory,
                directory,
                attempt,
                {
                    "stage": stage,
                    "attempt": attempt,
                    "rawResponse": (
                        problem.diagnostic_body if problem.diagnostic_body is not None else raw
                    ),
                    "code": problem.code,
                    "error": problem.detail,
                    **problem.diagnostic,
                },
            )
        if attempt == max_repairs or problem.terminal:
            raise fail(problem, attempt) from problem.cause
        prompt = (
            original
            + REPAIR_DATA_HEADER
            + (raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False))
            + "\n\n"
            + issue_header
            + "\n"
            + problem.detail
            + problem.repair_context
            + "\n"
            + repair_instruction
        )
    raise AssertionError("unreachable")


def model_validation_issues(exc: ValidationError) -> list[dict[str, str]]:
    issues = []
    for item in exc.errors(include_input=False, include_url=False):
        code = item["type"]
        location = safe_validation_location(dict(item))
        rule = item.get("ctx", {}).get("error")
        expected = item["msg"]
        if code in {"value_error", "assertion_error", "json_invalid"}:
            expected = str(rule) if isinstance(rule, ModelContractError) else "字段必须符合产物契约"
        issues.append(
            {
                "path": "$"
                + "".join(
                    f"[{part}]" if isinstance(part, int) else f".{part}" for part in location
                ),
                "code": code,
                "expected": expected,
                "actual": "",
            }
        )
    return issues


async def generate_validated[T](
    *,
    stage: str,
    inputs: str,
    generate: Callable[[str], Any],
    validate: Callable[[str], T | Awaitable[T]],
    diagnostic_dir: Path | None = None,
    report: Callable[[dict[str, Any]], None] | None = None,
    repair_instruction: str = "返回当前阶段完整结果，沿用原有 JSON/YAML 格式，不返回补丁或额外说明。",
    max_repairs: int = MAX_REPAIRS,
) -> tuple[str, T]:
    """Return the accepted text and its validated value from the same attempt."""

    async def check(raw: Any) -> tuple[tuple[str, T] | None, OutputProblem | None]:
        try:
            if not isinstance(raw, str):
                raise UserFacingError("模型结果必须为文本")
            validation = validate(raw)
            if inspect.isawaitable(validation):
                validation = await validation
        except ValidationError as exc:
            return None, OutputProblem(
                json.dumps(model_validation_issues(exc)[:20], ensure_ascii=False)
            )
        except yaml.MarkedYAMLError as exc:
            mark = exc.problem_mark
            location = f"（行 {mark.line + 1}，列 {mark.column + 1}）" if mark else ""
            return None, OutputProblem(f"YAML 解析失败{location}")
        except (ModelContractError, UserFacingError) as exc:
            return None, OutputProblem(
                str(exc), cause=exc if isinstance(exc, UserFacingError) else None
            )
        except (ValueError, yaml.YAMLError):
            return None, OutputProblem("当前产物与阶段格式或业务契约不一致")
        return (raw, validation), None

    def report_attempt(attempt: int) -> None:
        if attempt and report:
            report(
                {
                    "stage": stage,
                    "repairAttempt": attempt,
                    "maxRepairs": max_repairs,
                    "status": "repairing",
                }
            )

    directory_context = (
        diagnostic_run(diagnostic_dir / uuid4().hex, diagnostic_dir.absolute())
        if diagnostic_dir is not None
        else nullcontext(None)
    )
    with directory_context as directory:
        accepted = await repair_output(
            stage=stage,
            original=inputs,
            generate=generate,
            validate=check,
            fail=lambda problem, attempt: UserFacingError(
                f"{stage} 输出校验失败（共 {attempt + 1} 次调用）：{problem.detail[:600]}"
            ),
            directory=directory,
            report=report_attempt,
            max_repairs=max_repairs,
            repair_instruction=(
                "保留原始输入、用户要求和未涉及修改的业务内容，修复上述问题。"
                "不得编造接口、字段、定位器或业务预期，不为通过校验删除有效用例。"
                + repair_instruction
            ),
        )
        assert accepted is not None
        return accepted


class UniqueLoader(yaml.SafeLoader):
    pass


def _mapping(loader: UniqueLoader, node: yaml.MappingNode) -> dict:
    loader.flatten_mapping(node)
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node)
        if not isinstance(key, (str, int, float, bool, type(None))):
            raise ValueError("YAML 对象字段名必须是标量")
        if key in result:
            raise UserFacingError("YAML 重复字段")
        result[key] = loader.construct_object(value_node)
    return result


UniqueLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _mapping)


def parse_yaml(raw: str) -> Any:
    parsed = yaml.load(raw, Loader=UniqueLoader)
    try:
        json.dumps(parsed, allow_nan=False)
    except (ValueError, TypeError) as exc:
        raise ValueError("YAML 必须使用可转换为 JSON 的有限、无循环数据") from exc
    return parsed
