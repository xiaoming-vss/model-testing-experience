import asyncio
import json
import tempfile
import time
import unittest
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
from testing_agent_ai_worker.tasks.ui_case_generate import (
    browser_use_recorder,
    recorded_executor,
    recorded_replay,
)
from testing_agent_ai_worker.tasks.ui_case_generate.executor import UiCaseExecutor
from testing_agent_ai_worker.tasks.ui_case_generate.recorded_guards import Blocked
from testing_agent_ai_worker.tasks.ui_case_generate.recorded_live_preview import RecordedLivePreview
from tests.support.git import credentials
from tests.unit.tasks.ui_case_generate.test_source_dispatch import _RecordingPreparer, _task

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
        self.meta = self.task.payload.metadata
        self.client = Mock()
        self.client.post.return_value = {"runId": "run"}
        self.agent = AsyncMock()
        self.wrote = False
        self.mismatch = False
        self.explore = self.enterContext(
            patch.object(browser_use_recorder, "explore_browser_use", side_effect=self.record_steps)
        )
        self.verify = self.enterContext(
            patch.object(recorded_executor, "verify_repaired_steps", return_value=set())
        )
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
        for file in ("SKILL.md", "prompts/repair.md"):
            (directory / file).write_text(file)

    async def record_steps(self, recording, case, row):
        recording.secrets.add("SENSITIVE")
        row["stepsJson"] = [
            dict(
                orderNo=1,
                stepName="打开",
                keyword="open",
                operationValue="{{baseUrl}}",
                enabled=True,
                continueOnFailure=False,
            ),
            dict(
                orderNo=2,
                stepName="验证",
                keyword="assert_text",
                locatorType="text",
                locatorValue="名称",
                comparator="eq",
                operationValue="甲",
                enabled=True,
                continueOnFailure=False,
            ),
        ]
        mapping = row["stepMapping"][0]
        mapping.update(
            mappedStepOrders=[1, 2],
            expectationCoverage=[
                dict(quote=mapping["sourceExpected"], status="covered", stepOrder=2, reason="")
            ],
        )
        if self.mismatch:
            recording.mismatched_orders.add(2)
        return self.wrote

    def execute(self, answers=(), results=(SUCCESS,)):
        self.agent.side_effect = [Mock(content=json.dumps(answer)) for answer in answers]
        self.client.get.side_effect = [dict(runId="run", **result) for result in results]
        result = self.executor.execute(self.task, datetime.now().astimezone(), self.progress.append)
        self.assertEqual(result.status, TaskStatus.SUCCESS, result.error_message)
        self.yaml = yaml.safe_load(result.output_yaml)
        self.summary = json.loads(result.result_summary_json)
        self.artifact = json.loads(result.intermediate_json_text)["uiRecordedCases"]
        return self.artifact["cases"]

    def test_browser_only_and_poll_under_lease(self):
        self.assertEqual(required_skills(self.task), ["mtx-record-ui-test-case"])
        with bind_task_reads(
            TaskReadLease("worker", "attempt", "proof", lambda: time.monotonic() + 90)
        ):
            (row,) = self.execute(
                results=[
                    {"status": "pending"},
                    {"status": "queued"},
                    {"status": "claimed"},
                    {"status": "running"},
                    SUCCESS,
                ],
            )
        self.fetch.assert_not_called()
        self.agent.assert_not_awaited()
        self.explore.assert_awaited_once()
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
        (row,) = self.execute([PATCH], [FAIL, SUCCESS])
        self.assertEqual(row["metrics"]["sourceFilesRead"], 1)
        self.assertTrue(self.artifact["sourceRepository"]["sourceConsulted"])
        self.assertEqual(
            self.artifact["sourceRepository"]["commit"], self.meta["sourceRepository"]["commit"]
        )
        self.assertIn("locatorHints", self.agent.await_args.kwargs["input_text"])

    def test_partial_and_retry_merge(self):
        (passed,) = self.execute()
        self.meta.update(retryCaseIds=["C2"], preservedCases=[passed])
        self.meta["functionalCases"].append(dict(self.meta["functionalCases"][0], caseId="C2"))

        async def partial(recording, case, row):
            await self.record_steps(recording, case, row)
            row["stepsJson"].pop()
            row["limitations"] = ["不可表达"]
            mapping = row["stepMapping"][0]
            mapping["mappedStepOrders"] = [1]
            mapping["expectationCoverage"][0].update(
                status="excluded", stepOrder=None, reason="不可表达"
            )
            return False

        self.explore.side_effect = partial
        rows = self.execute()
        self.assertEqual(rows[0], passed)
        self.assertEqual(rows[1]["status"], "partial")
        self.assertEqual(rows[1]["stepMapping"][0]["expectationCoverage"][0]["status"], "excluded")
        self.assertEqual([item["orderNo"] for item in self.yaml], [1, 2])
        self.assertEqual(self.client.post.call_count, 2)

    def test_complete_defect_publishes_frozen_expectation_and_redacts(self):
        self.mismatch = True
        failure = dict(FAIL, errorMessage="断言失败 期望甲 实际SENSITIVE", tracePath="trace")
        (row,) = self.execute(results=[failure])
        self.assertEqual(row["status"], "suspected_defect")
        self.assertEqual(row["stepsJson"][-1]["operationValue"], "甲")
        self.assertEqual(row["replay"]["tracePath"], "trace")
        self.assertNotIn("SENSITIVE", str(row))
        self.assertEqual(row["coverage"], "full")
        self.assertEqual(self.yaml[0]["stepsJson"], row["stepsJson"])
        self.assertEqual(self.summary["caseCount"], 1)
        self.assertEqual(self.summary["recordedSummary"]["suspectedDefect"], 1)

    def test_incomplete_defect_remains_excluded(self):
        self.meta["functionalCases"][0]["content"]["steps"].append({"action": "关闭弹窗"})
        (row,) = self.execute(results=[dict(FAIL, errorMessage="断言失败")])
        self.assertEqual(row["status"], "suspected_defect")
        self.assertEqual(row["coverage"], "excluded")
        self.assertEqual(row["repairRounds"], 0)
        self.assertEqual(self.yaml, [])
        self.assertEqual(self.summary["caseCount"], 0)

    def test_wait_repair_updates_mapping_and_retains_mismatch(self):
        self.verify.return_value = {3}
        (row,) = self.execute(
            [{"waitMs": 300}],
            [FAIL, dict(status="failed", failedStepOrder=3)],
        )
        self.assertEqual(row["status"], "suspected_defect")
        self.assertEqual(row["repairRounds"], 1)
        self.assertEqual(row["stepMapping"][0]["expectationCoverage"][0]["stepOrder"], 3)
        self.assertEqual(self.yaml[0]["stepsJson"][2]["operationValue"], "甲")

    def test_repair_revalidates_then_replays_whole_case(self):
        (row,) = self.execute([PATCH], [dict(FAIL, errorMessage="locator SENSITIVE"), SUCCESS])
        self.assertEqual(row["status"], "verified")
        self.assertEqual(row["repairRounds"], 1)
        self.assertEqual(row["stepsJson"][1]["locatorValue"], "name")
        self.assertEqual(row["stepsJson"][1]["operationValue"], "甲")
        self.assertEqual(self.client.post.call_count, 2)
        self.verify.assert_awaited_once()
        self.assertEqual(self.verify.await_args.args[2], row["stepsJson"])
        self.assertEqual(self.agent.await_args.kwargs["tools"], ())
        prompt = self.agent.await_args.kwargs["input_text"]
        self.assertIn("SKILL.md", prompt)
        self.assertIn("prompts/repair.md", prompt)
        self.assertNotIn("SENSITIVE", prompt)

    def test_blocked_verification_never_replays_patch(self):
        self.verify.side_effect = Blocked("high_risk_action", "已拦截高危操作")
        (row,) = self.execute([PATCH], [FAIL])
        self.assertEqual(row["blockingCategory"], "high_risk_action")
        self.client.post.assert_called_once()
        self.assertEqual(self.yaml, [])

    def test_repair_bound(self):
        (row,) = self.execute([PATCH, {"waitMs": 300}], [FAIL] * 3)
        self.assertEqual(row["repairRounds"], 2)
        self.assertEqual(row["blockingCategory"], "repair_exhausted")
        self.assertEqual(self.client.post.call_count, 3)
        self.assertEqual(self.yaml, [])

    def test_forbidden_repair_preserves_assertion(self):
        (row,) = self.execute([dict(PATCH, operationValue="乙", comparator="contains")], [FAIL])
        self.assertEqual(row["blockingCategory"], "repair_exhausted")
        self.assertEqual(row["stepsJson"][-1]["operationValue"], "甲")
        self.client.post.assert_called_once()

    def test_unknown_submit_outcome_never_retried(self):
        self.meta["writeMode"] = "allow_write"
        self.wrote = True
        (row,) = self.execute(results=[dict(FAIL, errorMessage="timeout")])
        self.assertEqual(row["blockingCategory"], "test_data")
        self.client.post.assert_called_once()

    def test_timeout_and_lost_receipt(self):
        with patch.object(recorded_replay, "TIMEOUT_MS", 0):
            (row,) = self.execute()
        self.assertEqual(row["blockingCategory"], "replay_unavailable")
        self.client.post.reset_mock()
        self.client.post.side_effect = httpx.ReadTimeout("SECRET")
        (row,) = self.execute()
        self.assertEqual(row["blockingCategory"], "replay_unavailable")
        self.assertNotIn("SECRET", str(row))
        self.client.post.assert_called_once()

    def test_failure_does_not_stop_remaining_cases(self):
        self.meta["functionalCases"].append(dict(self.meta["functionalCases"][0], caseId="C2"))

        async def block_first(recording, case, row):
            if case["caseId"] == "C1":
                raise Blocked("captcha", "验证码")
            return await self.record_steps(recording, case, row)

        self.explore.side_effect = block_first
        rows = self.execute()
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


class PreviewTests(unittest.IsolatedAsyncioTestCase):
    async def test_in_process_preview_masks_credentials_and_forwards_frames(self):
        preview = RecordedLivePreview(Mock(), "/live-preview", lambda value: value)
        events = asyncio.Queue()
        preview._post = events.put
        async with preview:
            preview.emit_step(dict(masked=True, displayValue="SENSITIVE"))
            preview.emit_frame(dict(currentUrl="https://example.org", data="frame"))
            async with asyncio.timeout(2):
                uploads = [await events.get(), await events.get()]
        by_kind = {item["kind"]: item for item in uploads}
        self.assertEqual(by_kind["step"]["step"]["displayValue"], "••••")
        self.assertEqual(by_kind["frame"]["frame"]["data"], "frame")
        self.assertNotIn("SENSITIVE", str(uploads))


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
