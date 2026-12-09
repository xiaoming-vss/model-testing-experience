import json
import tempfile
import unittest
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from testing_agent_ai_worker.models.task import Task, TaskPayload
from testing_agent_ai_worker.skill_names import MATERIAL_SKILL
from testing_agent_ai_worker.tasks.requirement_analysis.material_stage import execute_material_stage

FIXTURES = Path(__file__).resolve().parents[4] / "tests/fixtures/requirement_artifacts"


def example(kind):
    name = "readable-material" if kind == "document-extraction" else kind
    return json.loads((FIXTURES / f"{name}.example.json").read_text())


class RepairTests(unittest.TestCase):
    def execute(self, root, stage, runner, progress, *, revision=False, richtext=False):
        config = {}
        if revision:
            config["revisionInstruction"] = "只修订已确认的入口说明"
            config["firstStepOutput"] = example("document-extraction")
        task = Task(
            task_id="task",
            attempt_id="run",
            task_type="requirement_analysis",
            checkpoint_enabled=True,
            current_stage=stage,
            config_json=json.dumps(config),
            payload=TaskPayload(document_type="richtext" if richtext else "word"),
        )
        return execute_material_stage(
            task=task,
            started_at=datetime.now().astimezone(),
            progress_callback=progress.append,
            config_path=None,
            workspace=Path(root),
            skill_runner=runner,
            source_downloader=SimpleNamespace(
                download_source=lambda **kw: Path(root) / "source.html",
                download_images=lambda **kw: [
                    {"fileId": "img", "sourcePath": str(Path(root) / "img.png")}
                ],
            ),
            first_skill_name=MATERIAL_SKILL,
        )

    def test_both_stages_repair_and_preserve_materials_and_revision(self):
        for stage, kind in (("extracting_text", "document-extraction"),):
            for revision in (False, True):
                with (
                    self.subTest(stage=stage, revision=revision),
                    tempfile.TemporaryDirectory() as root,
                ):
                    good = example(kind)
                    bad = deepcopy(good)
                    if stage == "extracting_text":
                        bad["functions"][0]["sections"][0]["items"][0]["materialBlockIds"] = [
                            "missing"
                        ]
                    runner = Mock(side_effect=[json.dumps(bad), json.dumps(good)])
                    progress = []
                    result = self.execute(
                        root, stage, runner, progress, revision=revision, richtext=True
                    )
                    self.assertEqual(runner.call_count, 2)
                    first, second = [call.kwargs for call in runner.call_args_list]
                    self.assertEqual(first["input_text"], second["input_text"])
                    self.assertEqual(first.get("media"), second.get("media"))
                    self.assertIn(
                        "materialBlockIds",
                        second["extra_instruction"],
                    )
                    self.assertIn("missing", second["extra_instruction"])
                    events = [
                        json.loads(p.result_summary_json)["outputValidation"]
                        for p in progress
                        if p.stage_status == "running"
                    ]
                    self.assertEqual(events[-1]["repairAttempt"], 1)
                    repairing = next(p for p in progress if p.stage_status == "running")
                    saved = json.loads(repairing.intermediate_json_text)
                    if revision:
                        self.assertEqual(saved["revisionInstruction"], "只修订已确认的入口说明")

                    self.assertEqual(json.loads(result.output_yaml), good)
                    records = list(Path(root).rglob("attempt-*.json"))
                    self.assertEqual(records, [])

    def test_exhaustion_never_publishes_invalid_output(self):
        with tempfile.TemporaryDirectory() as root:
            runner, progress = Mock(return_value="{}"), []
            with self.assertRaisesRegex(ValueError, "3 次"):
                self.execute(root, "extracting_text", runner, progress)
            self.assertEqual(runner.call_count, 3)
            self.assertTrue(all(json.loads(p.intermediate_json_text) == {} for p in progress))
            self.assertTrue(all(p.stage_status == "running" for p in progress))
            records = list(Path(root).rglob("attempt-*.json"))
            self.assertEqual(len(records), 3)
            self.assertTrue(all(p.stat().st_mode & 0o777 == 0o600 for p in records))
            self.assertTrue((records[0].parent / ".retain-until").is_file())

    def test_model_errors_and_truncation_do_not_trigger_repairs(self):
        for result in (
            RuntimeError("transport"),
            SimpleNamespace(content="{}", error="auth error"),
            SimpleNamespace(content="{}", finish_reason="length"),
        ):
            with self.subTest(result=result), tempfile.TemporaryDirectory() as root:
                runner = (
                    Mock(side_effect=result)
                    if isinstance(result, Exception)
                    else Mock(return_value=result)
                )
                with self.assertRaises((ValueError, RuntimeError)):
                    self.execute(root, "extracting_text", runner, [])
                self.assertEqual(runner.call_count, 1)

    def test_async_runner_repairs_invalid_json(self):
        calls = []

        async def runner(**kwargs):
            calls.append(kwargs)
            return "not json" if len(calls) == 1 else json.dumps(example("document-extraction"))

        with tempfile.TemporaryDirectory() as root:
            self.execute(root, "extracting_text", runner, [])
        self.assertEqual(len(calls), 2)

    def test_second_repair_can_succeed_without_resolving_business_questions(self):
        good = example("document-extraction")
        runner = Mock(side_effect=["not json", "{}", json.dumps(good)])
        progress = []
        with tempfile.TemporaryDirectory() as root:
            result = self.execute(root, "extracting_text", runner, progress)
            records = list(Path(root).rglob("attempt-*.json"))
            self.assertEqual(records, [])
        self.assertEqual(runner.call_count, 3)
        actual = json.loads(result.output_yaml)
        self.assertEqual(actual["questions"], good["questions"])
