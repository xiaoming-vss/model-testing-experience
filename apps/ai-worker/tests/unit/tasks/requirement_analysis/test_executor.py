import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from testing_agent_ai_worker.agent.base import AgentResult
from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.models.execution import TaskStatus
from testing_agent_ai_worker.models.task import Task, TaskPayload
from testing_agent_ai_worker.tasks.requirement_analysis.executor import (
    RequirementAnalysisExecutor,
)

FIXTURES = Path(__file__).resolve().parents[4] / "tests/fixtures/requirement_artifacts"
REVIEW_FIXTURES = Path(__file__).resolve().parents[4] / "tests/fixtures/requirement_review"


def artifact(name):
    return json.loads((FIXTURES / (name + ".example.json")).read_text())


def review_artifact(name):
    return json.loads((REVIEW_FIXTURES / (name + ".example.json")).read_text())


class RequirementAnalysisExecutorTests(unittest.TestCase):
    def task(self, **updates):
        return Task(
            task_id="worker",
            attempt_id="run",
            task_type=updates.pop("task_type", "requirement_analysis"),
            project_id="project",
            requirement_id="requirement",
            checkpoint_enabled=True,
            current_stage=updates.pop("current_stage", "extracting_text"),
            config_json=json.dumps(updates.pop("config", {})),
            payload=TaskPayload(
                document_type=updates.pop("document_type", "word"),
                document_download_url="/internal/ai-worker/tasks/worker/requirement-document",
                source_content="/v1/requirements/requirement/download",
                metadata={"workflowVersion": 2},
            ),
            **updates,
        )

    def executor(self, root, runner, downloads):
        def download(**kwargs):
            downloads.append(kwargs)
            return Path(root) / "source.txt"

        return RequirementAnalysisExecutor(
            agent_config=PiConfig(runtime_root=root),
            skill_runner=runner,
            source_downloader=SimpleNamespace(download_source=download),
        )

    def test_extraction_downloads_original_and_stops_for_review(self):
        calls, downloads, progress = [], [], []

        def runner(**kwargs):
            calls.append(kwargs)
            return json.dumps(artifact("readable-material"))

        with tempfile.TemporaryDirectory() as root:
            executor = self.executor(root, runner, downloads)
            task = self.task(document_type="docx")
            result = executor.execute(task, datetime.now().astimezone(), progress.append)
        self.assertEqual(result.status.value, "success")
        self.assertEqual(task.payload.document_type, "word")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["skill_name"], "mtx-organize-requirement-material")
        self.assertEqual(downloads[0]["document_download_url"], task.payload.document_download_url)
        self.assertEqual(
            json.loads(result.output_yaml),
            artifact("readable-material"),
        )

    def test_stage_downloads_are_private_and_removed_even_on_failure(self):
        with tempfile.TemporaryDirectory() as root:
            paths = []

            def download(*, workspace, **kwargs):
                source = workspace / "source.docx"
                source.write_bytes(b"input")
                paths.append(source)
                return source

            def run(**kwargs):
                self.assertEqual(paths[-1].read_bytes(), b"input")
                return json.dumps(artifact("readable-material"))

            executor = RequirementAnalysisExecutor(
                agent_config=PiConfig(runtime_root=root),
                skill_runner=run,
                source_downloader=SimpleNamespace(download_source=download),
            )
            executor.execute(self.task(), datetime.now().astimezone(), lambda _: None)
            self.assertFalse(paths[0].parent.exists())

            def interrupted(**kwargs):
                download(**kwargs)
                raise OSError("interrupted")

            executor.source_downloader = SimpleNamespace(download_source=interrupted)
            with self.assertRaises(OSError):
                executor.execute(
                    self.task(current_stage="requirement_review"),
                    datetime.now().astimezone(),
                    lambda _: None,
                )
            self.assertNotEqual(paths[0], paths[1])
            self.assertFalse(paths[1].parent.exists())

    def test_history_uses_compact_source_and_a_fresh_session(self):
        item = {
            "itemId": "a",
            "functionId": "f",
            "functionName": "保存",
            "sectionTitle": "功能使用与业务规则",
            "text": "保存成功后展示结果",
            "status": "confirmed",
            "materialBlockIds": ["block"],
        }
        material = {
            "requirementId": "requirement",
            "materialSnapshotId": "material",
            "items": [item],
        }
        source = {
            "schemaVersion": "0.1",
            "artifactType": "historical_requirement_relation_input",
            "currentRequirement": material,
            "historicalRequirements": [{**material, "requirementId": "old"}],
            "knownRelations": [],
        }
        output = {
            "schemaVersion": "0.1",
            "artifactType": "historical_requirement_relation_analysis",
            "requirementId": "requirement",
            "materialSnapshotId": "material",
            "relations": [],
            "openQuestions": [],
        }
        calls, downloads = [], []

        async def runner(**kwargs):
            calls.append(kwargs)
            return AgentResult(json.dumps(output), "stop")

        with tempfile.TemporaryDirectory() as root:
            executor = self.executor(root, runner, downloads)
            task = self.task(current_stage="historical_requirement_relations", document_type="")
            task.payload.source_content = json.dumps(source)
            result = executor.execute(task, datetime.now().astimezone(), lambda _: None)
            self.assertEqual(result.status, TaskStatus.SUCCESS)
            self.assertEqual(json.loads(result.output_yaml), output)
            self.assertEqual(calls[0]["session_key"], task.attempt_id)
            self.assertEqual(calls[0]["skill_name"], "mtx-analyze-historical-requirement-relations")
            self.assertEqual(json.loads(calls[0]["input_text"]), source)
            self.assertEqual(downloads, [])

            executor.attachment_downloader = SimpleNamespace(
                download=lambda **_: [{"sourcePath": "/tmp/old.png"}]
            )
            task.config_json = json.dumps(
                {
                    "revisionInstruction": "重新核对",
                    "historicalRequirementRelations": output,
                    "revisionAttachments": [{"fileId": "old"}],
                }
            )
            for extra in (" 重新核对 ", "独立补充"):
                task.payload.extra_instruction = extra
                executor.execute(task, datetime.now().astimezone(), lambda _: None)
                call = calls.pop()
                self.assertEqual(call["extra_instruction"].count("重新核对"), 1)
                self.assertEqual(
                    call["extra_instruction"].count("独立补充"), int(extra == "独立补充")
                )
                self.assertEqual(call["media"], ["/tmp/old.png"])
            task.config_json = "{}"
            output["materialSnapshotId"] = "unexpected"
            with self.assertRaisesRegex(ValueError, "结构或引用校验"):
                executor.execute(task, datetime.now().astimezone(), lambda _: None)

            source["historicalRequirements"] = []
            task.payload.source_content = json.dumps(source)
            result = executor.execute(task, datetime.now().astimezone(), lambda _: None)
            self.assertEqual(json.loads(result.output_yaml)["relations"], [])
            self.assertEqual(len(calls), 2)

    def test_review_stage_uses_review_skill_and_stops_for_manual_review(self):
        calls, downloads, progress = [], [], []

        def runner(**kwargs):
            calls.append(kwargs)
            return json.dumps(review_artifact("blocked"))

        with tempfile.TemporaryDirectory() as root:
            executor = self.executor(root, runner, downloads)
            task = self.task(current_stage="requirement_review", document_type="docx")
            result = executor.execute(task, datetime.now().astimezone(), progress.append)
        self.assertIsNone(result)
        self.assertEqual(task.payload.document_type, "word")
        self.assertEqual(calls[0]["skill_name"], "mtx-review-requirement")
        self.assertEqual(downloads[0]["document_download_url"], task.payload.document_download_url)
        self.assertEqual(len(progress), 1)
        self.assertEqual(progress[0].stage_status, "waiting_review")
        self.assertEqual(
            json.loads(progress[0].intermediate_json_text)["reviewOutput"],
            review_artifact("blocked"),
        )

    def test_review_stage_requires_checkpoint_review(self):
        with tempfile.TemporaryDirectory() as root:
            executor = self.executor(root, lambda **kw: self.fail("unexpected model call"), [])
            task = self.task(current_stage="requirement_review")
            task.checkpoint_enabled = False
            with self.assertRaisesRegex(ValueError, "人工审核"):
                executor.execute(task, datetime.now().astimezone(), lambda _: None)

    def test_new_material_cannot_run_unadapted_understanding(self):
        calls, downloads = [], []
        with tempfile.TemporaryDirectory() as root:
            executor = self.executor(root, lambda **kwargs: calls.append(kwargs), downloads)
            with self.assertRaisesRegex(ValueError, "不支持阶段"):
                executor.execute(
                    self.task(
                        current_stage="feature_understanding",
                        config={"firstStepOutput": artifact("readable-material")},
                    ),
                    datetime.now().astimezone(),
                    lambda _: None,
                )
        self.assertEqual(calls, [])
        self.assertEqual(downloads, [])

    def test_wrong_task_and_unsupported_document_fail_before_model(self):
        def runner(**kwargs):
            self.fail("unexpected model call")

        with tempfile.TemporaryDirectory() as root:
            executor = self.executor(root, runner, [])
            for task in [
                self.task(task_type="api_case_generate"),
                self.task(document_type="pdf"),
                self.task(document_type="text"),
            ]:
                result = executor.execute(task, datetime.now().astimezone(), lambda _: None)
                self.assertEqual(result.status, TaskStatus.FAILED)

    def test_retired_text_type_cannot_resume_understanding(self):
        with tempfile.TemporaryDirectory() as root:
            executor = self.executor(root, lambda **kw: self.fail("unexpected model call"), [])
            task = self.task(current_stage="feature_understanding", document_type="text")
            result = executor.execute(task, datetime.now().astimezone(), lambda _: None)
        self.assertEqual(result.status, TaskStatus.FAILED)
        self.assertIn("text", result.error_message or "")

    def test_unknown_stage_and_disabled_review_cannot_run(self):
        with tempfile.TemporaryDirectory() as root:
            executor = self.executor(root, lambda **kw: self.fail("unexpected model call"), [])
            task = self.task(current_stage="writing_requirement")
            with self.assertRaises(ValueError):
                executor.execute(task, datetime.now().astimezone(), lambda _: None)
            task.current_stage = "extracting_text"
            task.checkpoint_enabled = False
            with self.assertRaises(ValueError):
                executor.execute(task, datetime.now().astimezone(), lambda _: None)
