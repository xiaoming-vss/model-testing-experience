"""Review fillability against unchanged inputs; never rewrite candidate YAML."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import traceback
from pathlib import Path
from typing import Any, Callable, Literal, TypedDict
from uuid import uuid4

from testing_agent_ai_worker.tasks.retention import diagnostic_run, write_diagnostic
from testing_agent_ai_worker.tasks.runtime_json import (
    is_truncated,
    response_content,
    response_finish_reason,
    strict_json,
)

from ..output_repair import parse_yaml


def review_issues(raw: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    report = strict_json(raw)
    if not isinstance(report, dict) or set(report) != {"issues"}:
        raise ValueError("复核报告必须只有 issues 数组")
    issues = report["issues"]
    if not isinstance(issues, list):
        raise ValueError("issues 必须为数组")
    for index, issue in enumerate(issues, 1):
        if not isinstance(issue, dict) or set(issue) != {
            "caseIndex",
            "stepIndex",
            "code",
            "evidence",
            "repair",
        }:
            raise ValueError("复核问题字段不完整")
        case, step = issue["caseIndex"], issue["stepIndex"]
        if type(case) is not int or not 1 <= case <= len(rows):
            raise ValueError(f"issues[{index}].caseIndex 必须为 1..{len(rows)} 的候选用例编号")
        if type(step) is not int or not 1 <= step <= len(rows[case - 1]["stepsJson"]):
            raise ValueError(
                f"issues[{index}].stepIndex: 候选用例 {case} 仅有 "
                f"{len(rows[case - 1]['stepsJson'])} 步；按 candidateYaml 的步骤内容和 "
                "orderNo 定位，不使用原始设计的 sourceStepNo。保留问题证据，修正引用位置。"
            )
        if not isinstance(issue["code"], str) or issue["code"] not in {
            "runtime_value",
            "unfillable_assertion",
            "field_mismatch",
            "duplicate_gap",
            "identity",
            "coverage",
        }:
            raise ValueError("未知复核问题类型")
        if any(
            not isinstance(issue[k], str) or not issue[k].strip() for k in ("evidence", "repair")
        ):
            raise ValueError("复核问题必须包含证据和修正方向")
    return issues


REVIEW_TIMEOUT_SECONDS = 120
logger = logging.getLogger(__name__)


class SemanticReview(TypedDict):
    """Advisory outcome; incomplete never means an empty successful review."""

    status: Literal["completed", "incomplete"]
    issues: list[dict[str, Any]]
    errorCode: str


async def check_missing_semantics(
    *,
    raw: str,
    inputs: dict[str, Any],
    generate: Callable[[str], Any],
    diagnostic_dir: Path,
) -> SemanticReview:
    outcome: SemanticReview | None = None
    with diagnostic_run(
        diagnostic_dir / uuid4().hex,
        diagnostic_dir.absolute(),
        retain=lambda: outcome is not None and outcome["status"] == "incomplete",
    ) as directory:
        outcome = await _check_report(
            raw=raw, inputs=inputs, generate=generate, diagnostic_dir=directory
        )
        return outcome


async def _check_report(
    *,
    raw: str,
    inputs: dict[str, Any],
    generate: Callable[[str], Any],
    diagnostic_dir: Path,
) -> SemanticReview:
    rows = parse_yaml(raw)
    payload = {k: v for k, v in inputs.items() if k != "currentArtifact"}
    payload.update(taskMode="review", candidateYaml=raw)
    original = json.dumps(payload, ensure_ascii=False)
    prompt = original
    phase = "model_error"
    try:
        async with asyncio.timeout(REVIEW_TIMEOUT_SECONDS):
            # A malformed report may be repaired once, never the candidate YAML.
            for attempt in range(2):
                phase = "model_error"
                response = generate(prompt)
                if inspect.isawaitable(response):
                    response = await response
                if getattr(response, "error", None):
                    return SemanticReview(status="incomplete", issues=[], errorCode="model_error")
                text = response_content(response)
                if is_truncated(response_finish_reason(response)):
                    return SemanticReview(status="incomplete", issues=[], errorCode="truncated")
                phase = "invalid_report"
                error = None
                issues = []
                try:
                    if not isinstance(text, str):
                        raise ValueError("复核报告必须为文本")
                    issues = review_issues(text, rows)
                except ValueError as exc:
                    error = str(exc)
                if error is None:
                    return SemanticReview(status="completed", issues=issues, errorCode="")
                write_diagnostic(
                    diagnostic_dir,
                    diagnostic_dir,
                    attempt,
                    {
                        "stage": "ui_yaml_missing_review",
                        "code": "invalid_report",
                        "attempt": attempt,
                        "rawResponse": text,
                        "error": error,
                    },
                )
                prompt = f"{original}\n上一次复核报告：\n{text}\n报告格式问题：\n{error}"
    except TimeoutError:
        return SemanticReview(status="incomplete", issues=[], errorCode="timeout")
    except PermissionError:
        raise
    except Exception as exc:
        # Do not log provider exception text, prompts, output or credentials.
        logger.warning(
            "UI advisory review incomplete batch=%s error_type=%s stack=%s",
            inputs.get("batch", {}).get("index"),
            type(exc).__name__,
            "".join(traceback.format_tb(exc.__traceback__)),
        )
        return SemanticReview(status="incomplete", issues=[], errorCode=phase)
    return SemanticReview(status="incomplete", issues=[], errorCode="invalid_report")
