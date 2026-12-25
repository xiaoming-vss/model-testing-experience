import asyncio
import json
import tempfile
import time
import unittest
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx
import yaml

from testing_agent_ai_worker.agent.paths import resolve_task_workspace
from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.models.execution import TaskStatus
from testing_agent_ai_worker.platform.skills import required_skills
from testing_agent_ai_worker.platform.task_reads import (
    TaskReadLease,
    bind_task_reads,
    post_task_input,
)
from testing_agent_ai_worker.tasks.ui_case_generate import recorded_replay
from testing_agent_ai_worker.tasks.ui_case_generate.executor import UiCaseExecutor
from testing_agent_ai_worker.tasks.ui_case_generate.recorded_browser import (
    _GUARD,
    _STEP,
    Blocked,
    RecordedBrowser,
)
from tests.support.git import credentials
from tests.unit.tasks.ui_case_generate.test_source_dispatch import _RecordingPreparer, _task

OPEN = dict(
    sourceStepNo=1, step=dict(keyword="open", stepName="打开", operationValue="{{baseUrl}}")
)
SLEEP = dict(sourceStepNo=1, step=dict(keyword="sleep", stepName="等待", operationValue="500"))
RELOAD = dict(sourceStepNo=1, step=dict(keyword="reload", stepName="刷新"))
SIBLING = dict(
    sourceStepNo=1,
    step=dict(keyword="click", stepName="切换菜单", locatorType="text", locatorValue="视频采集"),
)


def click(label: str) -> dict:
    return dict(
        sourceStepNo=1,
        semanticLabel=label,
        step=dict(keyword="click", stepName=label, locatorType="text", locatorValue=label),
    )


EDIT = click("编辑任务")
CLOSE = click("关闭弹窗")
TOGGLE = click("自动AI标注总开关")
EXPECTED = "页面显示记录名称“甲”。"
ASSERT = dict(
    sourceStepNo=1,
    quote=EXPECTED,
    semanticLabel="名称",
    containerMarker="列表",
    step=dict(
        keyword="assert_text",
        stepName="验证",
        locatorType="text",
        locatorValue="名称",
        comparator="eq",
        operationValue="甲",
    ),
)
DONE = {"done": True}
SUCCESS = {"status": "success", "durationMs": 10}
FAIL = {
    "status": "failed",
    "errorMessage": "strict mode violation",
    "stepResults": [{"orderNo": 2, "status": "failed"}],
}
PATCH = {"locatorType": "test_id", "locatorValue": "name"}


class RecordedTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.task = _task(
            metadata=dict(
                uiWorkflowVersion="ui_recorded/1.0",
                uiEnvironment=dict(
                    environmentId="env", environmentName="测试环境", baseUrl="https://example.org"
                ),
                uiDraftReplayUrl="/replay",
                uiEnvVariablesResolveUrl="/resolve",
                sourceRepository={},
            )
        )
        self.task.bindings = []
        self.task.current_stage = "ui_yaml"
        self.meta = self.task.payload.metadata
        self.client = Mock()
        self.client.post.return_value = {"runId": "run"}
        self.agent = AsyncMock()
        self.browser = Mock(secret_values=set(), wrote=False)
        self.browser.observe = AsyncMock(return_value="page")
        self.browser.finish = AsyncMock()
        self.browser.route = AsyncMock(return_value="/")
        self.browser.perform = AsyncMock(return_value={})

        @asynccontextmanager
        async def start(*_):
            yield self.browser

        self.enterContext(patch.object(RecordedBrowser, "start", start))
        self.sleep = self.enterContext(patch.object(asyncio, "sleep", new_callable=AsyncMock))
        self.progress = []
        self.fetch = Mock(return_value=credentials())
        self.executor = UiCaseExecutor(
            agent_config=PiConfig(runtime_root=str(self.root)),
            client=self.client,
            credentials_fetcher=self.fetch,
            recorded_runner=self.agent,
            repository_source_preparer=_RecordingPreparer(self.root / "repo"),
        )

        directory = (
            resolve_task_workspace(self.executor.agent_config, self.task)
            / "skills"
            / "mtx-record-ui-test-case"
        )
        (directory / "prompts").mkdir(parents=True)
        for file in ("SKILL.md", "prompts/record.md", "prompts/repair.md"):
            (directory / file).write_text(file)

    def execute(self, answers, results=(SUCCESS,)):
        self.agent.side_effect = [Mock(content=json.dumps(answer)) for answer in answers]
        self.client.get.side_effect = [dict(runId="run", **result) for result in results]
        result = self.executor.execute(self.task, datetime.now().astimezone(), self.progress.append)
        self.assertEqual(result.status, TaskStatus.SUCCESS, result.error_message)
        self.yaml = yaml.safe_load(result.output_yaml)
        self.summary = json.loads(result.result_summary_json)
        self.artifact = json.loads(result.intermediate_json_text)["uiRecordedCases"]
        return self.artifact["cases"]

    def prompt_payload(self, index: int) -> dict:
        return json.loads(self.agent.await_args_list[index].kwargs["input_text"].rsplit("\n", 1)[1])

    def test_memory_is_redacted_and_retained_until_replaced(self):
        self.browser.secret_values.add("Secret42!")
        (row,) = self.execute(
            [dict(OPEN, memory="  已检查 Secret42!，试试总开关  "), dict(ASSERT, memory=" "), DONE]
        )
        self.assertEqual(self.prompt_payload(0)["memory"], "")
        for turn in (1, 2):
            self.assertEqual(self.prompt_payload(turn)["memory"], "已检查 <redacted>，试试总开关")
        self.assertNotIn("memory", row)

    def test_modal_backtrack_is_pruned_and_repeat_rejected_before_inline_toggle(self):
        self.browser.observe.side_effect = [
            "首页",
            "详情 [ref=e1]",
            "弹窗",
            "详情 [ref=f1e3]",
            "详情 [ref=e4]",
            "展开",
            "展开",
        ]
        (row,) = self.execute([OPEN, EDIT, CLOSE, EDIT, TOGGLE, ASSERT, DONE])
        after_close = self.prompt_payload(3)
        self.assertTrue(after_close["feedback"]["loopDetected"])
        self.assertEqual(after_close["feedback"]["prunedSteps"], 2)
        self.assertIn("编辑任务 → 关闭弹窗", after_close["triedDeadEnds"][0])
        self.assertEqual(after_close["stepMapping"][0]["mappedStepOrders"], [1])
        pivot = self.prompt_payload(4)
        self.assertEqual(pivot["triedDeadEnds"], after_close["triedDeadEnds"])
        self.assertTrue(pivot["feedback"]["loopDetected"])
        self.assertTrue(pivot["feedback"]["stagnated"])
        self.assertIn("禁止重复执行", pivot["feedback"]["hint"])
        self.assertEqual(
            [call.args[0]["stepName"] for call in self.browser.perform.await_args_list],
            ["打开", "编辑任务", "关闭弹窗", "自动AI标注总开关", "验证"],
        )
        self.assertEqual(row["status"], "verified")
        self.assertEqual(
            [s["stepName"] for s in row["stepsJson"]], ["打开", "自动AI标注总开关", "验证"]
        )
        self.assertEqual(row["stepMapping"][0]["mappedStepOrders"], [1, 2, 3])
        self.assertEqual(row["stepMapping"][0]["expectationCoverage"][0]["stepOrder"], 3)
        self.assertEqual(self.yaml[0]["stepsJson"], row["stepsJson"])

    def test_backtrack_keeps_assertions_saved_values_and_open(self):
        save = dict(EDIT, step=dict(EDIT["step"], saveTo=[dict(name="title", source="text")]))
        for protected in (dict(ASSERT, quote=""), save, OPEN):
            with self.subTest(keyword=protected["step"]["keyword"]):
                self.browser.observe.side_effect = ["首页", "详情", "弹窗", "详情", "详情"]
                (row,) = self.execute([OPEN, protected, CLOSE, ASSERT, DONE])
                self.assertEqual(row["status"], "verified")
                self.assertEqual(row["stepMapping"][0]["mappedStepOrders"], [1, 2, 3, 4])
                self.assertEqual(row["stepsJson"][1]["stepName"], protected["step"]["stepName"])

    def test_backtrack_keeps_writes_reported_by_result_or_browser(self):
        self.meta["writeMode"] = "allow_write"
        for source in ("result", "perform", "observe", "already_written"):
            with self.subTest(source=source):
                self.browser.wrote = source == "already_written"
                pages = iter(["首页", "详情", "弹窗", "详情", "详情"])

                def observe():
                    page = next(pages)
                    if source == "observe" and page == "弹窗":
                        self.browser.wrote = True
                    return page

                def perform(step, *args, **kwargs):
                    if step["stepName"] == "编辑任务":
                        if source == "perform":
                            self.browser.wrote = True
                        return {"wrote": source == "result"}
                    return {}

                self.browser.observe.side_effect = observe
                self.browser.perform.side_effect = perform
                (row,) = self.execute([OPEN, EDIT, CLOSE, ASSERT, DONE])
                self.assertEqual(row["status"], "verified")
                self.assertEqual(row["stepMapping"][0]["mappedStepOrders"], [1, 2, 3, 4])

    def test_pruned_locators_do_not_enter_verified_cache_or_leak_into_next_case(self):
        self.meta["functionalCases"].append(dict(self.meta["functionalCases"][0], caseId="C2"))
        self.browser.observe.side_effect = [
            "首页",
            "详情",
            "弹窗",
            "详情",
            "详情",
            "首页",
            "详情",
            "弹窗",
            "弹窗",
        ]
        first, second = self.execute(
            [
                OPEN,
                EDIT,
                dict(CLOSE, memory="编辑弹窗无开关"),
                ASSERT,
                DONE,
                OPEN,
                EDIT,
                ASSERT,
                DONE,
            ],
            [SUCCESS, SUCCESS],
        )
        self.assertEqual(first["status"], "verified")
        self.assertEqual(second["status"], "verified")
        self.assertEqual(self.prompt_payload(5)["memory"], "")
        self.assertEqual(self.prompt_payload(5)["triedDeadEnds"], [])
        self.assertEqual(second["metrics"]["cacheHits"], 1)  # Only the assertion was retained.

    def test_backtrack_does_not_span_functional_steps(self):
        self.meta["functionalCases"][0]["content"]["steps"].append({"action": "关闭弹窗"})
        self.browser.observe.side_effect = ["首页", "详情", "弹窗", "详情", "详情"]
        (row,) = self.execute([OPEN, EDIT, dict(CLOSE, sourceStepNo=2), ASSERT, DONE])
        self.assertEqual(row["status"], "verified")
        self.assertEqual(row["stepMapping"][0]["mappedStepOrders"], [1, 2, 4])
        self.assertEqual(row["stepMapping"][1]["mappedStepOrders"], [3])

    def test_third_dead_end_rejection_blocks_without_replay(self):
        self.browser.observe.side_effect = ["首页", "详情", "弹窗", "详情", "详情", "详情"]
        (row,) = self.execute([OPEN, EDIT, CLOSE, EDIT, EDIT, EDIT])
        self.assertEqual(row["blockingCategory"], "test_data")
        self.assertIn("相同无效路径", row["blockingReason"])
        self.assertEqual(row["metrics"]["llmCalls"], 6)
        self.assertEqual(self.browser.perform.await_count, 3)
        self.assertEqual(row["stepMapping"][0]["mappedStepOrders"], [1])
        self.client.post.assert_not_called()

    def test_first_non_open_action_auto_prepends_base_url_open_for_replay(self):
        tenant = dict(
            sourceStepNo=1,
            semanticLabel="租户名",
            containerMarker="登录",
            step=dict(
                keyword="input",
                stepName="输入租户名",
                locatorType="placeholder",
                locatorValue="请输入租户名",
                operationValue="zata",
            ),
        )
        self.browser.observe.side_effect = [
            'textbox "请输入租户名" [ref=e1]',
            'textbox "请输入租户名" [ref=e1]: <filled>',
            "首页名称：甲",
        ]
        (row,) = self.execute([tenant, ASSERT, DONE])
        self.assertEqual(row["status"], "verified")
        self.assertEqual([s["keyword"] for s in row["stepsJson"]], ["open", "input", "assert_text"])
        self.assertEqual(row["stepsJson"][0]["operationValue"], "{{baseUrl}}")
        self.assertEqual([s["orderNo"] for s in row["stepsJson"]], [1, 2, 3])
        self.assertEqual(row["stepMapping"][0]["mappedStepOrders"], [1, 2, 3])
        self.assertEqual(row["stepMapping"][0]["expectationCoverage"][0]["stepOrder"], 3)
        self.assertEqual(
            [call.args[0]["keyword"] for call in self.browser.perform.await_args_list],
            ["input", "assert_text"],
        )

    def test_duplicate_input_on_same_field_is_rejected_until_value_or_form_changes(self):
        tenant = dict(
            sourceStepNo=1,
            semanticLabel="租户名",
            containerMarker="登录",
            step=dict(
                keyword="input",
                stepName="输入租户名",
                locatorType="placeholder",
                locatorValue="请输入租户名",
                operationValue="zata",
            ),
        )
        username = dict(
            sourceStepNo=1,
            semanticLabel="用户名",
            containerMarker="登录",
            step=dict(
                keyword="input",
                stepName="输入用户名",
                locatorType="placeholder",
                locatorValue="请输入用户名",
                operationValue="admin",
            ),
        )
        self.browser.observe.side_effect = [
            "首页",
            'textbox "请输入租户名" [ref=e1]',
            'textbox "请输入租户名" [ref=e1]: <filled>',
            'textbox "请输入租户名" [ref=e1]: <filled>',
            'textbox "请输入租户名" [ref=e1]: <filled>\ntextbox "请输入用户名" [ref=e2]: <filled>',
            "首页名称：甲",
        ]
        (row,) = self.execute([OPEN, tenant, tenant, username, ASSERT, DONE])
        self.assertEqual(row["status"], "verified")
        feedback = self.prompt_payload(3)["feedback"]
        self.assertTrue(feedback["loopDetected"])
        self.assertIn("<filled>", feedback["hint"])
        self.assertEqual(
            [s["stepName"] for s in row["stepsJson"]],
            ["打开", "输入租户名", "输入用户名", "验证"],
        )

    def test_fourth_identical_action_is_rejected_despite_snapshot_drift(self):
        for action in (EDIT, dict(EDIT, step=dict(EDIT["step"], keyword="dblclick")), RELOAD):
            with self.subTest(keyword=action["step"]["keyword"]):
                self.agent.reset_mock()
                self.browser.perform.reset_mock()
                self.browser.observe.side_effect = [f"任务更新时间 10:00:0{i}" for i in range(7)]
                (row,) = self.execute([OPEN] + [action] * 4 + [ASSERT, DONE])
                self.assertEqual(row["status"], "verified")
                feedback = self.prompt_payload(5)["feedback"]
                self.assertTrue(feedback["loopDetected"])
                self.assertTrue(feedback["stagnated"])
                self.assertEqual(self.browser.perform.await_count, 5)
                self.assertEqual(row["stepMapping"][0]["mappedStepOrders"], [1, 2, 3, 4, 5])

    def test_third_sleep_redirects_to_sibling_without_recording_or_performing_it(self):
        self.task.payload.extra_instruction = "优先检查任务中心下的视频采集"
        self.browser.observe.side_effect = ["首页"] + ["暂无数据"] * 4 + ["名称：甲"] * 2
        (row,) = self.execute([OPEN, SLEEP, SLEEP, SLEEP, SIBLING, ASSERT, DONE])
        self.assertEqual(row["status"], "verified")
        pivot = self.prompt_payload(4)
        self.assertEqual(pivot["instruction"], self.task.payload.extra_instruction)
        self.assertTrue(pivot["feedback"]["stagnated"])
        self.assertEqual(pivot["feedback"]["consecutiveSleeps"], 2)
        self.assertIn("同级菜单", pivot["feedback"]["hint"])
        self.assertNotIn("stagnated", self.prompt_payload(5)["feedback"])
        steps = row["stepsJson"]
        self.assertEqual(pivot["steps"], steps[:3])
        self.assertEqual(
            [s["keyword"] for s in steps], ["open", "sleep", "sleep", "click", "assert_text"]
        )
        self.assertEqual([call.args[0] for call in self.browser.perform.await_args_list], steps)
        self.assertEqual(row["stepMapping"][0]["mappedStepOrders"], [1, 2, 3, 4, 5])
        self.assertEqual(self.yaml[0]["stepsJson"], steps)

    def test_three_rejected_sleeps_block_without_replay(self):
        (row,) = self.execute([OPEN] + [SLEEP] * 5)
        self.assertEqual(row["blockingCategory"], "test_data")
        self.assertIn("错误菜单", row["blockingReason"])
        self.assertEqual(row["metrics"]["llmCalls"], 6)
        self.assertTrue(self.prompt_payload(4)["feedback"]["stagnated"])
        self.assertTrue(self.prompt_payload(5)["feedback"]["stagnated"])
        self.assertEqual(self.browser.perform.await_count, 3)
        self.assertEqual(len(row["stepsJson"]), 3)
        self.client.post.assert_not_called()

    def test_unchanged_actions_warn_and_preserve_locator_feedback(self):
        self.browser.perform.side_effect = [{}, {}, {"ambiguous": True}, {}, {}]
        (row,) = self.execute([OPEN, RELOAD, SIBLING, SIBLING, ASSERT, DONE])
        feedback = self.prompt_payload(3)["feedback"]
        self.assertTrue(feedback["locatorAmbiguous"])
        self.assertTrue(feedback["stagnated"])
        self.assertEqual(feedback["unchangedTurns"], 3)
        self.assertIn("页签", feedback["hint"])
        self.assertEqual(row["status"], "verified")

    def test_repeated_reload_on_unchanged_page_is_bounded(self):
        self.browser.route.side_effect = ["/"] + ["/tasks"] * 5
        self.browser.observe.side_effect = [
            f"paragraph [ref={ref}]: 暂无数据"
            for ref in ("e1", "e1", "f1e1", "f2e1", "f2e1", "f2e1")
        ]
        (row,) = self.execute([OPEN] + [RELOAD] * 5)
        self.assertEqual(row["blockingCategory"], "test_data")
        self.assertEqual(self.browser.perform.await_count, 3)
        self.assertEqual(row["stepMapping"][0]["mappedStepOrders"], [1, 2, 3])
        self.assertIn("[ref=f2e1]", self.prompt_payload(3)["snapshot"])
        for index in (3, 4, 5):
            feedback = self.prompt_payload(index)["feedback"]
            self.assertTrue(feedback["stagnated"])
            self.assertEqual(feedback["unchangedTurns"], 2)
        self.client.post.assert_not_called()

    def test_unchanged_click_does_not_reset_reload_or_rejection_counts(self):
        (row,) = self.execute([OPEN, RELOAD, RELOAD, SIBLING, SLEEP, SLEEP, SLEEP, RELOAD])
        self.assertEqual(row["blockingCategory"], "test_data")
        self.assertEqual(self.prompt_payload(3)["feedback"]["unchangedTurns"], 2)
        self.assertEqual(self.prompt_payload(4)["feedback"]["unchangedTurns"], 3)
        self.assertTrue(self.prompt_payload(7)["feedback"]["stagnated"])
        self.assertEqual(
            [s["keyword"] for s in row["stepsJson"]], ["open", "reload", "click", "sleep", "sleep"]
        )

    def test_route_change_resets_wait_and_rejection_counts(self):
        self.browser.route.side_effect = ["/devices"] * 6 + ["/videos"] * 5
        (row,) = self.execute([OPEN] + [SLEEP] * 4 + [SIBLING] + [SLEEP] * 3 + [ASSERT, DONE])
        self.assertEqual(row["status"], "verified")
        self.assertNotIn("stagnated", self.prompt_payload(6)["feedback"])
        self.assertTrue(self.prompt_payload(9)["feedback"]["stagnated"])
        self.assertEqual(sum(s["keyword"] == "sleep" for s in row["stepsJson"]), 4)

    def test_browser_only_and_poll_under_lease(self):
        self.assertEqual(required_skills(self.task), ["mtx-record-ui-test-case"])
        with bind_task_reads(
            TaskReadLease("worker", "attempt", "proof", lambda: time.monotonic() + 90)
        ):
            (row,) = self.execute(
                [OPEN, ASSERT, DONE],
                [
                    {"status": "pending"},
                    {"status": "queued"},
                    {"status": "claimed"},
                    {"status": "running"},
                    SUCCESS,
                ],
            )
        self.fetch.assert_not_called()
        self.assertEqual(self.agent.await_args.kwargs["tools"], ())
        self.assertIn("prompts/record.md", self.agent.await_args.kwargs["input_text"])
        self.assertEqual(self.artifact["schemaVersion"], "ui_recorded_cases/1.0")
        self.assertIsNone(self.artifact["sourceRepository"])
        self.assertEqual(row["status"], "verified")
        self.assertEqual(self.summary["caseCount"], 1)
        self.assertEqual(self.yaml[0]["stepsJson"], row["stepsJson"])
        self.assertEqual(len(self.progress), 1)
        self.assertEqual(
            self.client.post.call_args.kwargs["headers"]["X-Worker-Lease-Proof"], "proof"
        )
        self.assertEqual(
            self.client.post.call_args.args[1],
            dict(
                attemptId="run-1",
                functionCaseId="C1",
                caseName="显示记录名称",
                stepsJson=row["stepsJson"],
                timeoutMs=180000,
            ),
        )
        self.assertEqual(self.client.get.call_count, 5)
        self.client.get.assert_called_with(
            "/replay/run",
            headers=unittest.mock.ANY,
            deadline_monotonic=unittest.mock.ANY,
            stopped=unittest.mock.ANY,
        )
        self.sleep.assert_awaited_with(2)

    def test_source_only_after_ambiguity(self):
        source = _task()
        self.task.bindings = source.bindings
        self.meta["sourceRepository"] = source.payload.metadata["sourceRepository"]
        self.browser.perform.side_effect = [{}, {"ambiguous": True}, {}]
        (row,) = self.execute([OPEN, ASSERT, ASSERT, DONE])
        self.assertEqual(row["metrics"]["sourceFilesRead"], 1)
        self.assertTrue(self.artifact["sourceRepository"]["sourceConsulted"])
        self.assertNotIn("locatorHints", self.agent.await_args_list[1].kwargs["input_text"])
        self.assertIn("locatorHints", self.agent.await_args_list[2].kwargs["input_text"])

    def test_duplicate_exclusions_preserve_coverage_but_list_one_limitation(self):
        reason = "平台不支持该预期"
        quotes = [EXPECTED[:4], EXPECTED[4:]]
        excluded = [dict(sourceStepNo=1, quote=q, excluded=reason) for q in quotes]
        (row,) = self.execute([OPEN, *excluded, DONE])
        self.assertEqual(row["status"], "partial")
        self.assertEqual(row["limitations"], [reason])
        coverage = row["stepMapping"][0]["expectationCoverage"]
        self.assertEqual([item["quote"] for item in coverage], quotes)

    def test_partial_and_retry_merge(self):
        (passed,) = self.execute([OPEN, ASSERT, DONE])
        self.meta.update(retryCaseIds=["C2"], preservedCases=[passed])
        self.meta["functionalCases"].append(dict(self.meta["functionalCases"][0], caseId="C2"))
        rows = self.execute([OPEN, dict(sourceStepNo=1, quote=EXPECTED, excluded="不可表达"), DONE])
        self.assertEqual(rows[0], passed)
        self.assertEqual(rows[1]["status"], "partial")
        self.assertEqual(rows[1]["stepMapping"][0]["expectationCoverage"][0]["status"], "excluded")
        self.assertEqual([item["orderNo"] for item in self.yaml], [1, 2])
        self.assertEqual(self.client.post.call_count, 2)

    def test_cache_reused_only_after_success(self):
        self.meta["functionalCases"].append(dict(self.meta["functionalCases"][0], caseId="C2"))
        step = ASSERT["step"].copy()
        del step["locatorValue"], step["locatorType"]
        rows = self.execute(
            [OPEN, ASSERT, DONE, OPEN, dict(ASSERT, step=step), DONE], [SUCCESS, SUCCESS]
        )
        self.assertEqual(rows[1]["metrics"]["cacheHits"], 1)
        self.assertEqual(rows[1]["stepsJson"][1]["locatorValue"], "名称")

    def test_complete_defect_publishes_frozen_expectation_and_redacts(self):
        self.browser.secret_values = {"SENSITIVE"}
        self.browser.perform.side_effect = [{}, dict(mismatch=True)]
        failure = dict(FAIL, errorMessage="断言失败 期望甲 实际SENSITIVE", tracePath="trace")
        (row,) = self.execute([OPEN, ASSERT], [failure])
        self.assertEqual(row["status"], "suspected_defect")
        self.assertEqual(row["stepsJson"][-1]["operationValue"], "甲")
        self.assertEqual(row["replay"]["tracePath"], "trace")
        self.assertNotIn("SENSITIVE", str(row))
        self.assertEqual(row["coverage"], "full")
        self.assertEqual(self.yaml[0]["stepsJson"], row["stepsJson"])
        self.assertEqual(self.summary["caseCount"], 1)
        self.assertEqual(self.summary["recordedSummary"]["suspectedDefect"], 1)

    def test_incomplete_mcp_defect_remains_excluded(self):
        self.meta["functionalCases"][0]["content"]["steps"].append({"action": "关闭弹窗"})
        self.browser.perform.side_effect = [{}, dict(mismatch=True)]
        (row,) = self.execute([OPEN, ASSERT], [dict(FAIL, errorMessage="断言失败")])
        self.assertEqual(row["status"], "suspected_defect")
        self.assertEqual(row["coverage"], "excluded")
        self.assertEqual(row["repairRounds"], 0)
        self.assertEqual(self.yaml, [])
        self.assertEqual(self.summary["caseCount"], 0)

    def test_wait_repair_before_mismatch_tracks_new_assertion_order(self):
        self.browser.perform.side_effect = lambda step, *args, **kwargs: dict(
            mismatch=step["keyword"] == "assert_text"
        )
        (row,) = self.execute(
            [OPEN, EDIT, ASSERT, {"waitMs": 300}],
            [dict(FAIL, errorMessage="click timeout"), dict(status="failed", failedStepOrder=4)],
        )
        self.assertEqual(row["status"], "suspected_defect")
        self.assertEqual(row["repairRounds"], 1)
        self.assertIn("正式执行", row["blockingReason"])
        self.assertEqual(row["stepMapping"][0]["expectationCoverage"][0]["stepOrder"], 4)
        self.assertEqual(self.yaml[0]["stepsJson"][3]["operationValue"], "甲")

    def test_mismatch_does_not_suppress_click_repair_at_same_order_in_next_case(self):
        self.meta["functionalCases"].append(dict(self.meta["functionalCases"][0], caseId="C2"))
        self.browser.perform.side_effect = lambda step, *args, case_id, **kwargs: dict(
            mismatch=case_id == "C1" and step["keyword"] == "assert_text"
        )
        timeout = dict(FAIL, errorMessage="timeout")
        first, second = self.execute(
            [OPEN, ASSERT, OPEN, EDIT, ASSERT, DONE, PATCH], [timeout, timeout, SUCCESS]
        )
        self.assertEqual(first["status"], "suspected_defect")
        self.assertEqual(first["repairRounds"], 0)
        self.assertEqual(second["status"], "verified")
        self.assertEqual(second["repairRounds"], 1)
        self.assertEqual(self.yaml[1]["stepsJson"][1]["locatorValue"], "name")

    def test_repair_revalidates_then_replays_whole_case(self):
        (row,) = self.execute([OPEN, ASSERT, DONE, PATCH], [FAIL, SUCCESS])
        self.assertEqual(row["status"], "verified")
        self.assertEqual(row["repairRounds"], 1)
        self.assertEqual(row["stepsJson"][1]["locatorValue"], "name")
        self.assertEqual(row["stepsJson"][1]["operationValue"], "甲")
        self.assertEqual(self.client.post.call_count, 2)
        self.assertEqual(self.browser.perform.await_count, 4)

    def test_repair_bound(self):
        (row,) = self.execute([OPEN, ASSERT, DONE, PATCH, {"waitMs": 300}], [FAIL] * 3)
        self.assertEqual(row["repairRounds"], 2)
        self.assertEqual(row["blockingCategory"], "repair_exhausted")
        self.assertEqual(self.client.post.call_count, 3)
        self.assertEqual(self.yaml, [])

    def test_no_replay_for_incomplete_draft(self):
        (row,) = self.execute([dict(OPEN, step=dict(OPEN["step"], missingFields=[{}]))])
        self.assertEqual(row["status"], "blocked")
        self.client.post.assert_not_called()

    def test_distinct_write_data_and_no_secret_in_repair_prompt(self):
        self.meta["writeMode"] = "allow_write"
        self.browser.secret_values.add("Secret42!")
        self.browser.observe.return_value = "Secret42!"
        action = dict(
            sourceStepNo=1,
            step=dict(
                keyword="input",
                stepName="填入",
                locatorType="label",
                locatorValue="名称",
                operationValue="record-__RUN_SUFFIX__",
            ),
        )
        (row,) = self.execute([OPEN, action, ASSERT, DONE])
        entered = self.browser.perform.await_args_list[1].args[0]["operationValue"]
        replayed = row["stepsJson"][1]["operationValue"]
        self.assertNotEqual(entered, replayed)
        self.assertNotIn("__RUN_SUFFIX__", entered + replayed)
        for call in self.agent.await_args_list[1:]:
            self.assertNotIn("Secret42!", call.kwargs["input_text"])

    def test_forbidden_repair_preserves_assertion(self):
        (row,) = self.execute(
            [OPEN, ASSERT, DONE, {"operationValue": "乙", "comparator": "contains"}], [FAIL]
        )
        self.assertEqual(row["blockingCategory"], "repair_exhausted")
        self.assertEqual(row["stepsJson"][-1]["operationValue"], "甲")
        self.client.post.assert_called_once()

    def test_unknown_submit_outcome_never_retried(self):
        self.meta["writeMode"] = "allow_write"
        self.browser.wrote = True
        (row,) = self.execute([OPEN, ASSERT, DONE], [dict(FAIL, errorMessage="timeout")])
        self.assertEqual(row["blockingCategory"], "test_data")
        self.client.post.assert_called_once()

    def test_timeout_and_lost_receipt(self):
        with patch.object(recorded_replay, "TIMEOUT_MS", 0):
            (row,) = self.execute([OPEN, ASSERT, DONE])
        self.assertEqual(row["blockingCategory"], "replay_unavailable")
        self.client.post.reset_mock()
        self.client.post.side_effect = httpx.ReadTimeout("SECRET")
        (row,) = self.execute([OPEN, ASSERT, DONE])
        self.assertEqual(row["blockingCategory"], "replay_unavailable")
        self.assertNotIn("SECRET", str(row))
        self.client.post.assert_called_once()

    def test_failure_does_not_stop_remaining_cases(self):
        self.meta["functionalCases"].append(dict(self.meta["functionalCases"][0], caseId="C2"))
        rows = self.execute([{"block": "captcha"}, OPEN, ASSERT, DONE])
        self.assertEqual(rows[0]["blockingCategory"], "captcha")
        self.assertEqual(rows[1]["status"], "verified")
        self.assertEqual(len(self.progress), 2)

    def test_unauthorized_post_loses_lease(self):
        from testing_agent_ai_worker.agent.cancellation import LeaseLostError

        self.client.post.side_effect = httpx.HTTPStatusError(
            "blocked",
            request=httpx.Request("POST", "https://example.org"),
            response=httpx.Response(403),
        )
        with (
            bind_task_reads(
                TaskReadLease("worker", "attempt", "proof", lambda: time.monotonic() + 90)
            ),
            self.assertRaises(LeaseLostError),
        ):
            post_task_input(self.client, "/replay", {})


class BrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_secret_resolution_redacts_snapshot_and_keeps_templates(self):
        browser = RecordedBrowser(Mock(), {"url": "https://example.org"}, "https://example.org")
        browser._code = AsyncMock(return_value="{}")
        await browser._start()
        client = Mock()
        client.post.return_value = {
            "values": {"password": "Secret42!"},
            "secretNames": ["password"],
        }
        step = dict(keyword="input", operationValue="{{password}}")
        await browser.perform(step, client, "/resolve")
        client.post.assert_called_once_with("/resolve", {"names": ["password"]})
        self.assertEqual(browser._code.call_args.args[1]["step"]["operationValue"], "Secret42!")
        self.assertEqual(step["operationValue"], "{{password}}")
        browser._require_origin = AsyncMock()
        browser._call = AsyncMock(
            return_value=(
                'textbox "请输入租户名" [active] [ref=e5]: zata\n'
                'textbox "请输入用户名" [ref=e6]\n'
                'textbox "请输入密码" [ref=e7]: Secret42!\n'
                'textbox "备注" [ref=e8]: ""\n'
                "Secret42! Secret42%21"
            )
        )
        observed = await browser.observe()
        self.assertNotIn("Secret42", observed)
        self.assertNotIn("zata", observed)
        self.assertIn('textbox "请输入租户名" [active] [ref=e5]: <filled>', observed)
        self.assertIn('textbox "请输入用户名" [ref=e6]\n', observed)
        self.assertIn('textbox "请输入密码" [ref=e7]: <filled>', observed)
        self.assertIn('textbox "备注" [ref=e8]: ""', observed)
        with self.assertRaises(Blocked):
            await browser.perform(
                dict(keyword="open", operationValue="https://other.org"), client, "/resolve"
            )

    async def test_match_semantics(self):
        self.assertNotIn("exact", _STEP)
        for method in ("getByText", "getByLabel", "getByRole", "getByPlaceholder", "getByTestId"):
            self.assertIn(method, _STEP)
        self.assertIn("l.count()!==1", _STEP)
        self.assertIn("!await l.isVisible()", _STEP)
        self.assertIn("url.origin !== a.origin", _GUARD)


class SnapshotTests(unittest.TestCase):
    def test_recorded_environment_only_carries_names(self):
        from testing_agent_ai_worker.platform.task_source import HttpClaimTaskSource
        from tests.unit.test_task_source import FakePlatformHttpClient

        client = FakePlatformHttpClient()
        claim = client.post("/claim", {})
        claim.update(taskType="ui_case_generate")
        snapshot = client.snapshot("/snapshot")
        snapshot.update(taskType="ui_case_generate", currentStage="ui_yaml")
        snapshot["run"].update(
            taskType="ui_case_generate",
            uiWorkflowVersion="ui_recorded/1.0",
            environmentId="env",
            baseUrl="https://test",
            environmentName="test",
            writeMode="allow_write",
            variables=[dict(name="password", value="SECRET")],
            retryCaseIds=["C1"],
            preservedCases=[],
            uiDraftReplayUrl="/replay",
            uiEnvVariablesResolveUrl="/resolve",
            uiLivePreviewUrl="/live-preview",
        )
        client.post = Mock(return_value=claim)
        client.snapshot = Mock(return_value=snapshot)
        task = HttpClaimTaskSource(
            client, "/claim", "/snapshot/{task_id}", "/credentials/{task_id}", "worker"
        ).poll_task()
        meta = task.payload.metadata
        self.assertEqual(meta["uiEnvironment"]["variableNames"], ["password"])
        self.assertNotIn("SECRET", str(meta))
        self.assertEqual(meta["writeMode"], "allow_write")
        self.assertEqual(meta["retryCaseIds"], ["C1"])
        self.assertEqual(meta["uiDraftReplayUrl"], "/replay")
        self.assertEqual(meta["uiEnvVariablesResolveUrl"], "/resolve")
        self.assertEqual(meta["uiLivePreviewUrl"], "/live-preview")


@unittest.skipUnless(
    Path("node_modules/.bin/playwright-mcp").exists(), "local Playwright MCP required"
)
class LocalBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def test_guarded_browser_against_local_form(self):
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from testing_agent_ai_worker.config.models import UiGenerationConfig

        requests = []

        class Form(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(b"""
                <p data-testid="name">Hello there</p>
                <input placeholder="Username here">
                <button onclick="fetch('/login',{method:'POST'})">Login</button>
                <button onclick="fetch('/save',{method:'POST'})">Save</button>
                <button onclick="fetch('/save',{method:'POST'})">Next</button>
                <button onclick="fetch('/pay',{method:'POST'})">Payment</button>
                <button>Alpha</button><button>Alphabet</button>
                """)

            def do_POST(self):
                requests.append(self.path)
                self.send_response(204)
                self.end_headers()

        server = ThreadingHTTPServer(("127.0.0.1", 0), Form)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"

        async def click(label):
            return await browser.perform(
                dict(keyword="click", locatorType="role", locatorValue="button::" + label), None, ""
            )

        async with RecordedBrowser.start(dict(url=url), UiGenerationConfig()) as browser:
            await browser.perform(
                dict(
                    keyword="input",
                    locatorType="placeholder",
                    locatorValue="Username",
                    operationValue="abc",
                    saveTo=[dict(name="saved", source="value")],
                ),
                None,
                "",
            )
            self.assertEqual(browser.values["saved"], "abc")
            for keyword, fields in [
                ("clear", dict(locatorType="placeholder", locatorValue="Username")),
                (
                    "press",
                    dict(locatorType="placeholder", locatorValue="Username", operationValue="Tab"),
                ),
                (
                    "wait_text",
                    dict(locatorType="test_id", locatorValue="name", operationValue="Hello"),
                ),
                (
                    "assert_visible",
                    dict(locatorType="text", locatorValue="Hello", operationValue="500"),
                ),
                (
                    "assert_hidden",
                    dict(locatorType="text", locatorValue="Missing", operationValue="500"),
                ),
                (
                    "assert_text",
                    dict(
                        locatorType="text",
                        locatorValue="Hello",
                        operationValue="Hello there",
                        comparator="eq",
                    ),
                ),
                ("assert_url", dict(operationValue=url, comparator="contains")),
                ("screenshot", {}),
                ("sleep", dict(operationValue="5")),
                ("dblclick", dict(locatorType="testid", locatorValue="name")),
                ("reload", {}),
                ("open", dict(operationValue="{{baseUrl}}")),
            ]:
                with self.subTest(keyword=keyword):
                    result = await browser.perform(dict(keyword=keyword, **fields), None, "")
                    self.assertFalse(
                        result.get("ambiguous") or result.get("mismatch") or result.get("timing")
                    )
            self.assertTrue((await click("Alpha"))["ambiguous"])
            await click("Login")
            await asyncio.sleep(0.15)
            self.assertEqual(requests, ["/login"])
            with self.assertRaises(Blocked) as block:
                await click("Save")
            self.assertEqual(block.exception.category, "write_mode_required")
            with self.assertRaises(Blocked) as block:
                await click("Next")
                await asyncio.sleep(0.15)
                await browser.observe()
            self.assertEqual(block.exception.category, "write_mode_required")
        async with RecordedBrowser.start(
            dict(url=url, writeMode="allow_write"), UiGenerationConfig()
        ) as browser:
            await click("Save")
            await asyncio.sleep(0.15)
            await browser.finish()
            with self.assertRaises(Blocked) as block:
                await click("Payment")
            self.assertEqual(block.exception.category, "high_risk_action")
        self.assertEqual(requests, ["/login", "/save"])

    async def test_live_preview_streams_cdp_frames_and_step_bounding_boxes(self):
        import base64
        import threading
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from testing_agent_ai_worker.config.models import UiGenerationConfig
        from testing_agent_ai_worker.tasks.ui_case_generate.recorded_live_preview import (
            RecordedLivePreview,
        )

        class Page(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write(
                    b"""<!doctype html><html><body>
                    <input placeholder="Tenant" />
                    <button id="go">Continue</button>
                    </body></html>"""
                )

        server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}"

        posted: list[dict] = []
        preview_client = Mock()

        def fake_post(path, body):
            posted.append(body)
            return {"hasViewers": True, "suggestedIntervalMs": 200}

        preview_client.post.side_effect = fake_post

        async with RecordedLivePreview(preview_client, "/live-preview", lambda x: x) as preview:
            self.assertTrue(preview.loopback_url.startswith("http://127.0.0.1:"))
            async with RecordedBrowser.start(
                dict(url=url), UiGenerationConfig(), preview
            ) as browser:
                await browser.perform(
                    dict(
                        orderNo=1,
                        stepName="输入租户",
                        keyword="input",
                        locatorType="placeholder",
                        locatorValue="Tenant",
                        operationValue="acme",
                    ),
                    None,
                    "",
                    case_id="fc-1",
                )
                await browser.perform(
                    dict(
                        orderNo=2,
                        stepName="点击继续",
                        keyword="click",
                        locatorType="css",
                        locatorValue="#go",
                    ),
                    None,
                    "",
                    case_id="fc-1",
                )
                await asyncio.sleep(0.4)

        frames = [item["frame"] for item in posted if item.get("kind") == "frame"]
        steps = [item["step"] for item in posted if item.get("kind") == "step"]
        self.assertGreaterEqual(len(frames), 1)
        jpeg_bytes = base64.b64decode(frames[0]["data"])
        self.assertTrue(jpeg_bytes.startswith(b"\xff\xd8"))
        self.assertGreaterEqual(len(steps), 2)
        located_boxes = [s["box"] for s in steps if s.get("box")]
        self.assertGreaterEqual(len(located_boxes), 2)
        self.assertGreater(located_boxes[0]["width"], 0)
        self.assertGreater(located_boxes[0]["height"], 0)
