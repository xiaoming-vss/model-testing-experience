"""Record one action at a time and publish only independently replayed cases."""

import asyncio
import json
import logging
import re
import time
from collections import Counter
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
import yaml

from testing_agent_ai_worker.agent.cancellation import run_task_async
from testing_agent_ai_worker.config.models import AgentBackendConfig, UiGenerationConfig
from testing_agent_ai_worker.core.errors import AgentOutputError, safe_traceback
from testing_agent_ai_worker.models.execution import TaskProgress, TaskResult, TaskStatus
from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.platform.http_client import PlatformHttpClient
from testing_agent_ai_worker.platform.task_reads import read_task_input
from testing_agent_ai_worker.skill_names import UI_RECORDED_SKILL
from testing_agent_ai_worker.tasks.runtime_json import strict_json, strip_json_fence

from .browser_use_session import verify_repaired_steps
from .chain import RECORDED_VERSION
from .executor import _validate_ui_stage_yaml
from .recorded_guards import Blocked, BrowserUnavailable
from .recorded_live_preview import RecordedLivePreview
from .recorded_replay import BLOCKS, classify, empty_replay, replay

LOGGER = logging.getLogger(__name__)


def _yaml(rows: list[dict]) -> str:
    items = []
    for row in rows:
        steps = row["stepsJson"]
        if not steps or any(not s["enabled"] or s["continueOnFailure"] for s in steps):
            raise ValueError("录制步骤未完成")
        items.append(dict(orderNo=len(items) + 1, name=row["name"], enabled=True, stepsJson=steps))
    output = yaml.safe_dump(items, allow_unicode=True, sort_keys=False)
    _validate_ui_stage_yaml(output)
    return output


def _hints(root: Path, label: str, metrics: dict) -> list[str]:
    """Return only static locator attributes near the unresolved label."""
    hints = []
    if not label:
        return hints
    for path in root.rglob("*"):
        if metrics["sourceFilesRead"] >= 100 or len(hints) >= 8:
            break
        if path.suffix not in {".vue", ".jsx", ".tsx", ".html", ".svelte"} or path.is_symlink():
            continue
        if not path.is_file() or not path.resolve().is_relative_to(root.resolve()):
            continue
        with path.open(encoding="utf8", errors="replace") as file:
            source = file.read(128000)
        metrics["sourceFilesRead"] += 1
        pos = source.find(label)
        if pos >= 0:
            hints.extend(
                re.findall(
                    r"""(?:data-testid|placeholder|aria-label|id)=["'][^"'<>\n]{1,80}["']""",
                    source[max(0, pos - 300) : pos + 300],
                )
            )
    return hints[:8]


def _row(case: dict) -> dict:
    mapping = [
        dict(
            sourceStepNo=i,
            sourceAction=s["action"],
            sourceExpected=s.get("expected") or "",
            mappedStepOrders=[],
            expectationCoverage=[],
        )
        for i, s in enumerate(case["content"]["steps"], 1)
    ]
    return dict(
        functionCaseId=case["caseId"],
        functionCaseTitle=case["title"],
        module=case.get("module") or "",
        name=case["title"],
        status="blocked",
        coverage="excluded",
        limitations=[],
        blockingCategory=None,
        blockingReason=None,
        repairRounds=0,
        stepsJson=[],
        stepMapping=mapping,
        replay=empty_replay(),
        metrics=dict(
            exploreDurationMs=0, replayDurationMs=0, llmCalls=0, sourceFilesRead=0, cacheHits=0
        ),
    )


def _complete(row: dict) -> None:
    for mapping in row["stepMapping"]:
        quotes = "".join(e["quote"] for e in mapping["expectationCoverage"])
        if not mapping["mappedStepOrders"] or quotes != mapping["sourceExpected"]:
            raise Blocked("test_data", "功能步骤或预期未完整映射")
    row["coverage"] = "partial" if row["limitations"] else "full"


def _materialize(steps: list[dict], suffix: str) -> list[dict]:
    return json.loads(json.dumps(steps).replace("__RUN_SUFFIX__", suffix))


class Recording:
    def __init__(
        self,
        task: Task,
        client: PlatformHttpClient,
        settings: UiGenerationConfig,
        workspace: Path,
        config_path: str,
        prompt_runner: Callable,
        source_root: Path | None,
        agent_config: AgentBackendConfig | None = None,
    ):
        self.agent_config = agent_config
        self.vision = settings.vision_enabled()
        self.task, self.client, self.settings = task, client, settings
        self.workspace, self.config_path, self.runner = workspace, config_path, prompt_runner
        directory = workspace / "skills" / UI_RECORDED_SKILL
        try:
            common = (directory / "SKILL.md").read_text(encoding="utf8")
            self.repair_prompt = (
                common + "\n" + (directory / "prompts/repair.md").read_text(encoding="utf8")
            )
        except OSError:
            raise ValueError("录制式 UI 技能文件缺失") from None
        self.root = source_root
        self.meta = task.payload.metadata
        self.env = self.meta.get("uiEnvironment") or {}
        self.mode = self.meta.get("writeMode", "read_only")
        if self.mode not in {"read_only", "allow_write"} or not self.env.get("baseUrl"):
            raise ValueError("缺少有效 UI 环境或写入模式")
        self.secrets: set[str] = set()
        self.login_variables: list[str] = []
        self.state_assertions: list[dict] = []
        self.mismatched_orders: set[int] = set()
        self.preview: RecordedLivePreview | None = None

    def clean(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self.clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.clean(v) for v in value]
        if isinstance(value, str):
            for secret in sorted(self.secrets, key=len, reverse=True):
                if secret:
                    value = value.replace(secret, "<redacted>").replace(
                        json.dumps(secret, ensure_ascii=False)[1:-1], "<redacted>"
                    )
        return value

    async def ask(self, case: dict, row: dict, **context) -> dict:
        row["metrics"]["llmCalls"] += 1
        payload = dict(
            functionalCase=case,
            writeMode=self.mode,
            steps=row["stepsJson"],
            stepMapping=row["stepMapping"],
            instruction=self.task.payload.extra_instruction,
            loginVariables=self.login_variables,
            variableNames=[
                name for name in self.env.get("variableNames", []) if isinstance(name, str)
            ],
            **context,
        )
        response = await self.runner(
            tools=(),
            workspace=str(self.workspace),
            config_path=self.config_path,
            session_key=f"{self.task.session_key}:repair:{uuid4().hex}",
            input_text=self.repair_prompt
            + "\n"
            + json.dumps(self.clean(payload), ensure_ascii=False),
        )
        answer = strict_json(strip_json_fence(response.content))
        if not isinstance(answer, dict):
            raise ValueError
        if answer.get("block") in BLOCKS:
            raise Blocked(answer["block"], str(answer.get("reason") or "无法完成操作"))
        return answer

    async def repair(self, case: dict, row: dict, templates: list[dict]) -> None:
        evidence = row["replay"]
        order = evidence["failedStepOrder"]
        if type(order) is not int or not 1 <= order <= len(templates):
            raise Blocked("repair_exhausted", "回放缺少失败步骤序号")
        target = templates[order - 1]
        hints = []
        if self.root and target.get("locatorValue"):
            hints = await asyncio.to_thread(
                _hints, self.root, target["locatorValue"], row["metrics"]
            )
        patch = await self.ask(
            case, row, phase="repair", failure=evidence, failedStep=target, locatorHints=hints
        )
        if self.clean(patch) != patch:
            raise Blocked("test_data", "修复步骤包含敏感信息")
        fields = set(patch)
        if (
            fields in ({"locatorValue"}, {"locatorValue", "locatorType"})
            and "locatorValue" in target
        ):
            if target in self.state_assertions:
                # A switch state is part of the locator. Never repair it away.
                raise Blocked("repair_exhausted", "不能替换可见性断言中的状态条件")
            target.update(
                locatorValue=patch["locatorValue"],
                locatorType=patch.get("locatorType", target["locatorType"]),
            )
        elif fields == {"timeoutMs"} and target["keyword"] in {
            "assert_visible",
            "sleep",
        }:
            if (
                type(patch["timeoutMs"]) is not int
                or not int(target["operationValue"]) < patch["timeoutMs"] <= 30000
            ):
                raise Blocked("repair_exhausted", "等待时间超出录制范围")
            target["operationValue"] = str(patch["timeoutMs"])
        elif fields == {"waitMs"} and type(patch["waitMs"]) is int and 0 < patch["waitMs"] <= 10000:
            if order == 1 and target["keyword"] == "open":
                raise Blocked("environment", evidence["errorMessage"] or "测试页面打开超时")
            templates.insert(
                order - 1,
                dict(
                    keyword="sleep",
                    stepName="等待页面稳定",
                    operationValue=str(patch["waitMs"]),
                    enabled=True,
                    continueOnFailure=False,
                ),
            )
            for i, step in enumerate(templates, 1):
                step["orderNo"] = i
            self.mismatched_orders = {i + (i >= order) for i in self.mismatched_orders}
            for m in row["stepMapping"]:
                orders = m["mappedStepOrders"]
                m["mappedStepOrders"] = [i + (i >= order) for i in orders]
                if order in orders:
                    m["mappedStepOrders"].insert(orders.index(order), order)
                for e in m["expectationCoverage"]:
                    if (e["stepOrder"] or 0) >= order:
                        e["stepOrder"] += 1
        elif order == 1 and target["keyword"] == "open":
            raise Blocked("environment", evidence["errorMessage"] or "测试页面打开超时")
        else:
            raise Blocked("repair_exhausted", "仅允许修复定位和等待，禁止修改断言预期")
        _yaml([dict(row, stepsJson=templates)])
        from .browser_use_recorder import BrowserUseRecorder

        verifier = BrowserUseRecorder(self, case, row)
        async with asyncio.timeout(self.settings.browser_exploration_seconds):
            self.mismatched_orders.update(
                await verify_repaired_steps(
                    verifier.browser,
                    self.settings,
                    templates,
                    verifier.render,
                    known_mismatches=self.mismatched_orders,
                    state_assertion_orders={step["orderNo"] for step in self.state_assertions},
                )
            )

    async def record(
        self, case: dict, row: dict, *, case_index: int = 1, total_cases: int = 1
    ) -> None:
        self.state_assertions.clear()
        self.mismatched_orders.clear()
        self.login_variables.clear()
        if path := self.meta.get("uiSurfaceBrowserUrl"):
            data = await asyncio.to_thread(read_task_input, self.client, path)
            if data and data.get("loginNote"):
                self.secrets.add(data["loginNote"])
                # Only references to existing replayable variables can leave the bridge.
                self.login_variables = [
                    name
                    for name in self.env.get("variableNames", [])
                    if "{{" + name + "}}" in data["loginNote"]
                ]
        start = time.monotonic()
        if self.preview is not None:
            self.preview.emit_phase(
                "exploring",
                case_index=case_index,
                total_cases=total_cases,
                function_case_id=case["caseId"],
                function_case_title=row["functionCaseTitle"],
                message="正在启动浏览器探索并录制操作步骤",
            )
        try:
            async with asyncio.timeout(self.settings.browser_exploration_seconds):
                from .browser_use_recorder import explore_browser_use

                wrote = await explore_browser_use(self, case, row)
        finally:
            row["metrics"]["exploreDurationMs"] = int((time.monotonic() - start) * 1000)
        templates = row["stepsJson"]
        while True:
            row["stepsJson"] = _materialize(templates, uuid4().hex[:12])
            _yaml([row])
            if self.preview is not None:
                self.preview.emit_phase(
                    "replaying",
                    case_index=case_index,
                    total_cases=total_cases,
                    function_case_id=case["caseId"],
                    function_case_title=row["functionCaseTitle"],
                    repair_round=row["repairRounds"],
                    message="正在提交独立回放验证",
                )
            await replay(
                self.client,
                self.meta.get("uiDraftReplayUrl"),
                self.task.attempt_id,
                row,
                self.clean,
            )
            decision = classify(
                row["replay"],
                mismatched_orders=self.mismatched_orders,
                state_assertion_orders={step["orderNo"] for step in self.state_assertions},
            )
            if decision == "success":
                _complete(row)
                row["status"] = "verified" if row["coverage"] == "full" else "partial"
                return
            if decision == "suspected_defect":
                try:
                    _complete(row)
                except Blocked:
                    row["coverage"] = "excluded"
                row.update(
                    status=decision,
                    blockingReason=row["replay"]["errorMessage"]
                    or "录制时当前环境数据与预期状态不一致，已按预期保留断言，以正式执行结果为准",
                )
                return
            if decision != "repair":
                raise Blocked(decision, row["replay"]["errorMessage"] or "回放未成功")
            if wrote:
                raise Blocked("test_data", "写入结果需先查证，禁止自动重复提交")
            if row["repairRounds"] >= 2:
                raise Blocked("repair_exhausted", "两轮修复后仍未通过回放")
            row["repairRounds"] += 1
            if self.preview is not None:
                self.preview.emit_phase(
                    "repairing",
                    case_index=case_index,
                    total_cases=total_cases,
                    function_case_id=case["caseId"],
                    function_case_title=row["functionCaseTitle"],
                    repair_round=row["repairRounds"],
                    message=f"正在执行第 {row['repairRounds']} 轮自动修复",
                )
            await self.repair(case, row, templates)

    async def run(self, progress: Callable) -> list[dict]:
        cases = self.meta.get("functionalCases")
        retry = set(self.meta.get("retryCaseIds") or [])
        if not cases or not retry.issubset({case["caseId"] for case in cases}):
            raise ValueError("缺少正式功能用例快照")
        rows = {
            r["functionCaseId"]: r
            for r in self.meta.get("preservedCases") or []
            if retry and r["functionCaseId"] not in retry
        }
        names = {row["name"] for row in rows.values()}
        active_cases = [case for case in cases if not retry or case["caseId"] in retry]
        total_cases = len(active_cases)
        preview = RecordedLivePreview(
            self.client, str(self.meta.get("uiLivePreviewUrl") or ""), self.clean
        )
        self.preview = preview
        async with preview:
            preview.emit_phase(
                "launching",
                case_index=0,
                total_cases=total_cases,
                message="正在准备录制任务",
            )
            for idx, case in enumerate(active_cases, 1):
                row = _row(case)
                if row["name"] in names:
                    row["name"] += f" ({case['caseId']})"
                names.add(row["name"])
                try:
                    await self.record(case, row, case_index=idx, total_cases=total_cases)
                except Blocked as exc:
                    row.update(blockingCategory=exc.category, blockingReason=exc.reason)
                except (
                    ValueError,
                    KeyError,
                    TypeError,
                    AgentOutputError,
                    BrowserUnavailable,
                    OSError,
                    httpx.HTTPError,
                    ExceptionGroup,
                ) as exc:
                    LOGGER.warning(
                        "UI recording task_id=%s error=%s\n%s",
                        self.task.task_id,
                        type(exc).__name__,
                        safe_traceback(exc),
                    )
                    row.update(
                        blockingCategory="environment",
                        blockingReason="录制失败，请检查浏览器环境和步骤格式",
                    )
                rows[case["caseId"]] = self.clean(row)
                progress(
                    TaskProgress(
                        task_id=self.task.task_id,
                        attempt_id=self.task.attempt_id,
                        current_stage="ui_yaml",
                        stage_status="running",
                        intermediate_json_text="{}",
                        result_summary_json=json.dumps(
                            dict(
                                functionCaseId=case["caseId"],
                                status=row["status"],
                                completed=len(rows),
                            )
                        ),
                    )
                )
            preview.emit_phase(
                "finishing",
                case_index=total_cases,
                total_cases=total_cases,
                message="正在汇总录制候选",
            )
        self.preview = None
        order = dict.fromkeys([case["caseId"] for case in cases] + list(rows))
        return [rows[key] for key in order if key in rows]


def execute_recorded(
    *,
    task: Task,
    started_at: datetime,
    progress_callback: Callable,
    source_root: Path | None,
    workspace: Path,
    config_path: str,
    settings: UiGenerationConfig,
    prompt_runner: Callable,
    client: PlatformHttpClient,
    agent_config: AgentBackendConfig | None = None,
) -> TaskResult:
    recording = Recording(
        task, client, settings, workspace, config_path, prompt_runner, source_root, agent_config
    )
    rows = run_task_async(recording.run(progress_callback))
    env = recording.env
    source = None
    if source_root:
        pin = recording.meta["sourceRepository"]
        source = dict(
            softwareRepositoryId=pin.get("softwareRepositoryId")
            or getattr(task.bindings[0], "softwareRepositoryId", None)
            or task.bindings[0].binding_id
            or pin.get("repositoryId"),
            pathWithNamespace=pin["pathWithNamespace"],
            branch=pin["branch"],
            commit=pin.get("commit") or recording.meta.get("sourceCommit"),
            sourceConsulted=any(r["metrics"]["sourceFilesRead"] for r in rows),
        )
    artifact = dict(
        schemaVersion="ui_recorded_cases/1.0",
        environmentId=env.get("environmentId") or env.get("id"),
        environmentName=env.get("environmentName") or env.get("name", ""),
        baseUrl=env["baseUrl"],
        writeMode=recording.mode,
        sourceRepository=source,
        cases=rows,
    )
    accepted = [
        r
        for r in rows
        if (r["status"] in {"verified", "partial"} and r["replay"]["status"] == "success")
        or (
            r["status"] == "suspected_defect"
            and r["coverage"] in {"full", "partial"}
            and bool(r["stepsJson"])
        )
    ]
    counts = Counter(r["status"] for r in rows)
    summary = dict(
        uiWorkflowVersion=RECORDED_VERSION,
        stage="ui_yaml",
        caseCount=len(accepted),
        recordedSummary=dict(
            total=len(rows),
            verified=counts["verified"],
            partial=counts["partial"],
            blocked=counts["blocked"],
            suspectedDefect=counts["suspected_defect"],
        ),
    )
    return TaskResult(
        task_id=task.task_id,
        attempt_id=task.attempt_id,
        generate_task_id=task.generate_task_id,
        status=TaskStatus.SUCCESS,
        output_yaml=_yaml(accepted),
        started_at=started_at,
        finished_at=datetime.now().astimezone(),
        result_summary_json=json.dumps(summary),
        intermediate_json_text=json.dumps({"uiRecordedCases": artifact}, ensure_ascii=False),
    )
