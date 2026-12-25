"""Lease-bound draft replay. Only status reads may be retried."""

import asyncio
import re
import time
from collections.abc import Callable

import httpx

from testing_agent_ai_worker.platform.http_client import PlatformHttpClient
from testing_agent_ai_worker.platform.task_paths import task_segment
from testing_agent_ai_worker.platform.task_reads import post_task_input, read_task_input

from .recorded_browser import Blocked

TIMEOUT_MS = 180000


def empty_replay() -> dict:
    return dict(
        runId="",
        status="not_run",
        durationMs=0,
        failedStepOrder=None,
        errorMessage="",
        tracePath="",
        stepResults=[],
    )


async def replay(
    client: PlatformHttpClient, url: str, attempt: str, row: dict, clean: Callable
) -> None:
    evidence = row["replay"] = empty_replay()
    if not url:
        raise Blocked("replay_unavailable", "未配置独立回放接口")
    body = dict(
        attemptId=attempt,
        functionCaseId=row["functionCaseId"],
        caseName=row["name"],
        stepsJson=row["stepsJson"],
        timeoutMs=TIMEOUT_MS,
    )
    deadline = time.monotonic() + TIMEOUT_MS / 1000
    try:
        async with asyncio.timeout(TIMEOUT_MS / 1000):
            receipt = await asyncio.to_thread(post_task_input, client, url, body)
            run_id = receipt["runId"]
            if not isinstance(run_id, str) or not run_id:
                raise ValueError
            evidence["runId"] = run_id
            path = url.rstrip("/") + "/" + task_segment(run_id)
            while True:
                await asyncio.sleep(2)
                result = await asyncio.to_thread(read_task_input, client, path, cutoff=deadline)
                if result["runId"] != run_id or time.monotonic() >= deadline:
                    raise ValueError
                if result["status"] not in ("pending", "queued", "claimed", "running"):
                    break
    except (TimeoutError, httpx.HTTPError, KeyError, TypeError, ValueError):
        evidence.update(status="error", errorMessage="回放超时或接口不可用，请先核实运行状态")
        raise Blocked("replay_unavailable", evidence["errorMessage"]) from None
    for key in ("status", "durationMs", "tracePath", "errorMessage", "failedStepOrder"):
        if result.get(key) is not None:
            evidence[key] = clean(result[key])
    # Exclude environment variable payloads and extraction values from agent inputs.
    fields = {
        "orderNo",
        "stepOrder",
        "stepName",
        "keyword",
        "status",
        "success",
        "actualValue",
        "errorMessage",
        "durationMs",
        "screenshotPath",
    }
    for item in result.get("stepResults") or []:
        if not isinstance(item, dict):
            raise Blocked("replay_unavailable", "回放步骤结果不合法")
        item = clean({k: v for k, v in item.items() if k in fields})
        evidence["stepResults"].append(item)
        if item.get("success") is False or item.get("status") in ("failed", "error"):
            evidence["status"] = "failed"
            evidence["failedStepOrder"] = (
                evidence["failedStepOrder"] or item.get("orderNo") or item.get("stepOrder")
            )
            if not evidence["errorMessage"]:
                evidence["errorMessage"] = item.get("errorMessage", "")
    row["metrics"]["replayDurationMs"] += evidence["durationMs"]
    if evidence["status"] == "success" and evidence["failedStepOrder"] is not None:
        evidence["status"] = "failed"


BLOCKS = {
    "captcha": r"captcha|验证码|人机验证",
    "permission": r"permission|forbidden|无权限|权限不足|403",
    "auth": r"unauthorized|登录|login|401|authentication",
    "test_data": r"test_data|测试数据|变量未定义|数据已存在|提交结果不明",
    "locator_ambiguous": r"locator_ambiguous|无法唯一|ambiguous",
    "high_risk_action": r"high_risk_action|高危操作",
    "write_mode_required": r"write_mode_required|只读模式",
    "environment": r"环境不可用|net::|connection refused|environment",
}


def classify(
    evidence: dict,
    *,
    mismatched_orders: set[int] | None = None,
    state_assertion_orders: set[int] | None = None,
) -> str:
    if evidence["status"] == "success":
        return "success"
    failed_order = evidence.get("failedStepOrder")
    if mismatched_orders and failed_order in mismatched_orders:
        return "suspected_defect"
    if state_assertion_orders and failed_order in state_assertion_orders:
        for step in evidence["stepResults"]:
            order = step.get("orderNo") or step.get("stepOrder")
            if order == failed_order and step.get("keyword") == "assert_visible":
                error = step.get("errorMessage") or evidence["errorMessage"]
                if re.search(r"timeout|timed out|超时", error, re.I):
                    return "suspected_defect"
    message = " ".join(
        [evidence["errorMessage"]]
        + [str(x.get("errorMessage") or "") for x in evidence["stepResults"]]
    )
    if re.search("断言失败|期望.*实际|assertion failed|expected.*actual|mismatch", message, re.I):
        return "suspected_defect"
    for category, pattern in BLOCKS.items():
        if re.search(pattern, message, re.I):
            return category
    if evidence["status"] in {"failed", "error"} and re.search(
        r"locator|strict.mode|timeout|timed out|wait|定位|超时|等待|匹配到", message, re.I
    ):
        return "repair"
    if any(
        x.get("actualValue") is not None
        and x.get("keyword", "").startswith("assert_")
        and x.get("status") == "failed"
        for x in evidence["stepResults"]
    ):
        return "suspected_defect"
    return "environment" if evidence["status"] == "failed" else "replay_unavailable"
