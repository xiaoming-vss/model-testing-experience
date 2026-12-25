"""Record one action at a time and publish only independently replayed cases."""

import asyncio
import hashlib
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

from .chain import RECORDED_VERSION
from .executor import _validate_ui_stage_yaml
from .recorded_browser import Blocked, RecordedBrowser
from .recorded_live_preview import RecordedLivePreview
from .recorded_replay import BLOCKS, classify, empty_replay, replay
from .surface_browser import BrowserUnavailable
from .ui_step_extract import normalize_save_to

LOGGER = logging.getLogger(__name__)

STAGNATION_HINT = (
    "页面连续操作后无变化，停止等待或刷新；请检查同级菜单/页签或筛选条件。"
    "若正在登录或填表，按 steps 继续下一项。"
)


def _yaml(rows: list[dict]) -> str:
    items = []
    for row in rows:
        steps = row["stepsJson"]
        if not steps or any(
            s.get("missingFields") or not s["enabled"] or s["continueOnFailure"] for s in steps
        ):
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


def _prune_backtrack(row: dict, step_meta: list[dict], pending: dict) -> list[dict]:
    """Remove the longest read-only suffix returning to a prior recorded state."""
    last = step_meta[-1]
    cut = len(step_meta)
    for start in range(len(step_meta) - 1, 0, -1):
        meta = step_meta[start]
        if not meta["prunable"] or meta["source_step_no"] != last["source_step_no"]:
            break
        if step_meta[start - 1]["state_after"] == last["state_after"]:
            cut = start
    if cut == len(step_meta):
        return []

    pruned = step_meta[cut:]
    del step_meta[cut:]
    del row["stepsJson"][cut:]
    mapping = row["stepMapping"][last["source_step_no"] - 1]
    del mapping["mappedStepOrders"][-len(pruned) :]
    for key, (order, _) in list(pending.items()):
        if order > cut:
            del pending[key]
    return pruned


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
        self.engine, self.vision = settings.recording_options()
        self.task, self.client, self.settings = task, client, settings
        self.workspace, self.config_path, self.runner = workspace, config_path, prompt_runner
        directory = workspace / "skills" / UI_RECORDED_SKILL
        try:
            common = (directory / "SKILL.md").read_text(encoding="utf8")
            self.prompts = {
                phase: common
                + "\n"
                + (directory / "prompts" / f"{phase}.md").read_text(encoding="utf8")
                for phase in ("record", "repair")
            }
        except OSError:
            raise ValueError("录制式 UI 技能文件缺失") from None
        self.root = source_root
        self.meta = task.payload.metadata
        self.env = self.meta.get("uiEnvironment") or {}
        self.mode = self.meta.get("writeMode", "read_only")
        if self.mode not in {"read_only", "allow_write"} or not self.env.get("baseUrl"):
            raise ValueError("缺少有效 UI 环境或写入模式")
        self.cache: dict[tuple[str, str, str], dict[str, str]] = {}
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
            session_key=f"{self.task.session_key}:record:{uuid4().hex}",
            input_text=self.prompts[context["phase"]]
            + "\n"
            + json.dumps(self.clean(payload), ensure_ascii=False),
        )
        answer = strict_json(strip_json_fence(response.content))
        if not isinstance(answer, dict):
            raise ValueError
        if answer.get("block") in BLOCKS:
            raise Blocked(answer["block"], str(answer.get("reason") or "无法完成操作"))
        return answer

    async def act(
        self,
        browser: RecordedBrowser,
        step: dict,
        suffix: str,
        *,
        case_id: str = "",
        repair_round: int = 0,
    ) -> dict:
        try:
            return await browser.perform(
                _materialize([step], suffix)[0],
                self.client,
                self.meta.get("uiEnvVariablesResolveUrl", ""),
                case_id=case_id,
                repair_round=repair_round,
            )
        finally:
            self.secrets.update(browser.secret_values)

    async def explore(self, case: dict, row: dict, browser: RecordedBrowser, pending: dict) -> None:
        suffix = uuid4().hex[:12]
        steps = row["stepsJson"]
        feedback = {}
        memory = ""
        tried_dead_ends: list[str] = []
        step_meta: list[dict] = []
        last_appended = False
        dead_end_actions = set()
        same_action_count = Counter()
        recent_inputs: set[tuple[str, str, str, str]] = set()
        seen_states = set()
        failures = 0
        consecutive_sleeps = stagnation_rejects = 0
        unchanged_turns = unchanged_reloads = 0
        previous_state = last_action = None
        for _ in range(80):
            snapshot = await browser.observe()
            route = await browser.route()
            # Playwright renumbers refs on reload even when the page is identical.
            stable_snapshot = re.sub(r"\[ref=(?:f\d+)?e\d+\]", "[ref]", snapshot)
            state = (route, hashlib.sha256(stable_snapshot.encode("utf-8")).digest())
            if last_appended:
                last = step_meta[-1]
                last["state_after"] = state
                if browser.wrote:
                    # The browser's write flag is sticky and can first appear during observation.
                    last["prunable"] = False
                # Unchanged snapshots (including redacted form inputs) are not backtracks.
                pruned = (
                    _prune_backtrack(row, step_meta, pending) if state != previous_state else []
                )
                if pruned:
                    first = pruned[0]
                    dead_end_actions.add(
                        (first["source_step_no"], first["state_before"], first["action_sig"])
                    )
                    names = " → ".join(meta["step_name"] for meta in pruned[:4])
                    summary = f"在 {route} 尝试「{names}」后回到原页面，目标不在此路径"
                    if summary in tried_dead_ends:
                        tried_dead_ends.remove(summary)
                    tried_dead_ends.append(summary)
                    del tried_dead_ends[:-12]
                    feedback.update(
                        loopDetected=True,
                        prunedSteps=len(pruned),
                        hint="刚才的操作折返回到了原页面状态，已自动移除该无效路径并记入 "
                        "triedDeadEnds。请勿重复同一路径，改查当前页其他控件（如总开关/折叠面板）或同级菜单",
                    )
                elif last_action != "sleep" and (
                    state not in seen_states
                    or last_action.startswith("assert_")
                    or (
                        len(step_meta) > 1
                        and last["source_step_no"] > step_meta[-2]["source_step_no"]
                    )
                ):
                    stagnation_rejects = 0
                last_appended = False
            seen_states.add(state)
            if state != previous_state:
                unchanged_turns = unchanged_reloads = 0
            elif last_action:
                unchanged_turns += 1
                if last_action == "reload":
                    unchanged_reloads += 1
                if unchanged_turns >= 3 or unchanged_reloads >= 2:
                    feedback.update(
                        stagnated=True, unchangedTurns=unchanged_turns, hint=STAGNATION_HINT
                    )
            # Rejected proposals and exclusions do not execute a browser action.
            previous_state, last_action = state, None
            answer = await self.ask(
                case,
                row,
                phase="record",
                snapshot=snapshot,
                feedback=feedback,
                memory=memory,
                triedDeadEnds=tried_dead_ends,
            )
            note = answer.get("memory")
            if isinstance(note, str) and note.strip():
                memory = self.clean(note.strip())[:500]
            if answer.get("done") is True:
                _complete(row)
                return
            index = answer["sourceStepNo"]
            if type(index) is not int or not 1 <= index <= len(row["stepMapping"]):
                raise ValueError
            mapping = row["stepMapping"][index - 1]
            quote = answer.get("quote", "")
            prior = "".join(e["quote"] for e in mapping["expectationCoverage"])
            if not isinstance(quote, str) or not mapping["sourceExpected"].startswith(
                prior + quote
            ):
                raise ValueError
            if reason := answer.get("excluded"):
                if not quote or not isinstance(reason, str):
                    raise ValueError
                mapping["expectationCoverage"].append(
                    dict(quote=quote, status="excluded", stepOrder=None, reason=reason)
                )
                if reason not in row["limitations"]:
                    row["limitations"].append(reason)
                continue
            keyword = answer["step"]["keyword"]
            implicit_open = (
                dict(
                    orderNo=1,
                    stepName="打开测试页面",
                    keyword="open",
                    operationValue="{{baseUrl}}",
                    enabled=True,
                    continueOnFailure=False,
                )
                if not steps and keyword != "open"
                else None
            )
            step = dict(
                answer["step"],
                orderNo=len(steps) + (2 if implicit_open else 1),
                enabled=True,
                continueOnFailure=False,
            )
            if quote and not keyword.startswith("assert_"):
                raise ValueError
            label = answer.get("semanticLabel", "")
            key = (route, answer.get("containerMarker", ""), label)
            cached = self.cache.get(key)
            if cached and (
                not step.get("locatorValue") or all(step.get(k) == v for k, v in cached.items())
            ):
                step.update(cached)
                row["metrics"]["cacheHits"] += 1
            if "saveTo" in step:
                step["saveTo"] = normalize_save_to(step, field_path="step")
            action_sig = (
                route,
                keyword,
                str(step.get("locatorType") or ""),
                str(step.get("locatorValue") or ""),
            )
            exploratory = not (quote or step.get("saveTo") or keyword.startswith("assert_"))
            repeated_dead_end = exploratory and (index, state, action_sig) in dead_end_actions
            input_sig = (
                route,
                str(step.get("locatorType") or ""),
                str(step.get("locatorValue") or ""),
                str(step.get("operationValue") or ""),
            )
            repeated_input = exploratory and keyword == "input" and input_sig in recent_inputs
            count_action = exploratory and keyword in {"click", "dblclick", "reload"}
            action_key = (index, *action_sig)
            loop_detected = (
                repeated_dead_end
                or repeated_input
                or (count_action and same_action_count[action_key] >= 3)
            )
            too_many_sleeps = keyword == "sleep" and consecutive_sleeps >= 2
            unchanged_reload = (
                keyword == "reload" and unchanged_turns >= 2 and unchanged_reloads > 0
            )
            if loop_detected or too_many_sleeps or unchanged_reload:
                stagnation_rejects += 1
                if stagnation_rejects >= 3:
                    raise Blocked(
                        "test_data",
                        "探索多次进入相同无效路径且未找到目标控件，请检查功能步骤描述或在重试时补充探索提示"
                        if loop_detected
                        else "页面连续等待无变化，请检查是否进入错误菜单或在重试时补充入口提示",
                    )
                if loop_detected:
                    feedback = dict(
                        loopDetected=True,
                        stagnated=True,
                        hint=(
                            "该输入框已填入相同值（快照中显示为 <filled>），禁止重复 input；"
                            "请继续填写下一个字段或点击按钮"
                            if repeated_input
                            else "该操作先前已尝试并折返到原页面，禁止重复执行；"
                            "请检查当前页面其他控件或同级菜单，若确认不存在再报告阻塞"
                            if repeated_dead_end
                            else "当前功能步骤已执行三次相同操作，禁止重复执行；请检查其他控件或同级菜单"
                        ),
                    )
                elif too_many_sleeps:
                    feedback = {
                        "stagnated": True,
                        "consecutiveSleeps": consecutive_sleeps,
                        "hint": "页面连续等待无变化，禁止继续 sleep；请检查同级菜单/页签或其他入口，"
                        "若已排查全部候选入口仍无数据再报告阻塞",
                    }
                else:
                    feedback = dict(
                        stagnated=True, unchangedTurns=unchanged_turns, hint=STAGNATION_HINT
                    )
                continue
            _yaml(
                [
                    dict(
                        row,
                        stepsJson=steps + ([implicit_open] if implicit_open else []) + [step],
                    )
                ]
            )
            wrote_before = browser.wrote
            result = await self.act(browser, step, suffix, case_id=case["caseId"])
            last_action = keyword
            consecutive_sleeps = consecutive_sleeps + 1 if keyword == "sleep" else 0
            if result.get("ambiguous") or result.get("timing"):
                failures += 1
                if failures >= 4:
                    raise Blocked("locator_ambiguous", "页面无法唯一定位目标")
                feedback = {"failedStep": step, "locatorAmbiguous": bool(result.get("ambiguous"))}
                if result.get("ambiguous") and self.root:
                    feedback["locatorHints"] = await asyncio.to_thread(
                        _hints, self.root, label or step.get("locatorValue", ""), row["metrics"]
                    )
                if browser.wrote:
                    raise Blocked("test_data", "已提交，请查证结果后再试")
                continue
            if count_action:
                same_action_count[action_key] += 1
            if keyword == "input":
                recent_inputs.add(input_sig)
            elif keyword in {"open", "reload", "click", "dblclick", "press", "clear"}:
                recent_inputs.clear()
            if label and "locatorValue" in step:
                pending[key] = (step["orderNo"], step["locatorValue"])
            failures = 0
            if implicit_open is not None:
                step_meta.append(
                    dict(
                        state_before=state,
                        state_after=state,
                        source_step_no=index,
                        action_sig=(route, "open", "", ""),
                        step_name=implicit_open["stepName"],
                        prunable=False,
                    )
                )
                steps.append(implicit_open)
                mapping["mappedStepOrders"].append(len(steps))
            step_wrote = bool(result.get("wrote")) or (not wrote_before and browser.wrote)
            step_meta.append(
                dict(
                    state_before=state,
                    state_after=None,
                    source_step_no=index,
                    action_sig=action_sig,
                    step_name=str(step.get("stepName") or keyword),
                    prunable=exploratory and not step_wrote and keyword != "open",
                )
            )
            last_appended = True
            steps.append(step)
            mapping["mappedStepOrders"].append(len(steps))
            if quote:
                mapping["expectationCoverage"].append(
                    dict(quote=quote, status="covered", stepOrder=len(steps), reason="")
                )
            feedback = {"mismatch": bool(result.get("mismatch"))}
            if feedback["mismatch"]:
                # Freeze the observed expectation immediately. Replay is the authority.
                self.mismatched_orders.add(step["orderNo"])
                return
        raise Blocked("locator_ambiguous", "未能在探索预算内完成定位")

    async def repair(self, case: dict, row: dict, credentials: dict, templates: list[dict]) -> None:
        evidence = row["replay"]
        order = evidence["failedStepOrder"]
        if type(order) is not int or not 1 <= order <= len(templates):
            raise Blocked("repair_exhausted", "回放缺少失败步骤序号")
        patch = await self.ask(
            case, row, phase="repair", failure=evidence, failedStep=templates[order - 1]
        )
        target = templates[order - 1]
        if "locatorValue" in patch and "locatorValue" in target:
            if target in self.state_assertions:
                # A switch state is part of the locator. Never repair it away.
                raise Blocked("repair_exhausted", "不能替换可见性断言中的状态条件")
            target.update(
                locatorValue=patch["locatorValue"],
                locatorType=patch.get("locatorType", target["locatorType"]),
            )
        elif "timeoutMs" in patch and target["keyword"] in {
            "assert_visible",
            "assert_hidden",
            "sleep",
        }:
            if int(patch["timeoutMs"]) <= int(target["operationValue"]):
                raise ValueError
            target["operationValue"] = str(patch["timeoutMs"])
        elif type(patch.get("waitMs")) is int and 0 < patch["waitMs"] <= 10000:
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
        # Check the repaired target in a fresh guarded browser before handing it to replay.
        async with RecordedBrowser.start(credentials, self.settings, self.preview) as browser:
            suffix = uuid4().hex[:12]
            for step in templates:
                result = await self.act(
                    browser,
                    step,
                    suffix,
                    case_id=case["caseId"],
                    repair_round=row["repairRounds"],
                )
                if result.get("ambiguous") or result.get("timing"):
                    raise Blocked("locator_ambiguous", "修复后仍无法唯一定位")
            await browser.finish()

    async def record(
        self, case: dict, row: dict, *, case_index: int = 1, total_cases: int = 1
    ) -> None:
        self.state_assertions.clear()
        self.mismatched_orders.clear()
        credentials = {"url": self.env["baseUrl"], "writeMode": self.mode}
        if path := self.meta.get("uiSurfaceBrowserUrl"):
            data = await asyncio.to_thread(read_task_input, self.client, path)
            if data and data.get("loginNote"):
                credentials["loginNote"] = data["loginNote"]
                self.secrets.add(data["loginNote"])
                # Only references to existing replayable variables can leave the bridge.
                self.login_variables = [
                    name
                    for name in self.env.get("variableNames", [])
                    if "{{" + name + "}}" in data["loginNote"]
                ]
        pending = {}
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
                if self.engine == "browser_use":
                    from .browser_use_recorder import explore_browser_use

                    wrote = await explore_browser_use(self, case, row)
                else:
                    async with RecordedBrowser.start(
                        credentials, self.settings, self.preview
                    ) as browser:
                        await self.explore(case, row, browser, pending)
                        await browser.finish()
                        wrote = browser.wrote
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
                if not row["repairRounds"]:
                    for key, (order, value) in pending.items():
                        if "__RUN_SUFFIX__" not in value:
                            self.cache[key] = dict(
                                locatorType=templates[order - 1]["locatorType"], locatorValue=value
                            )
                return
            if decision == "suspected_defect":
                try:
                    _complete(row)
                except Blocked:
                    # MCP may freeze a mismatch before the remaining steps are mapped.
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
            await self.repair(case, row, credentials, templates)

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
