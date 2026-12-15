import json
import tempfile
import unittest
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

from testing_agent_ai_worker.agent.base import AgentResult
from testing_agent_ai_worker.models.task import Task, TaskPayload
from testing_agent_ai_worker.platform.skills import required_skills
from testing_agent_ai_worker.tasks import perf_generation as perf


class PerfGenerationTest(unittest.TestCase):
    def test_all_stages(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(perf, "create_agent") as factory,
            patch.object(perf, "resolve_task_workspace", return_value=Path(tmp)),
            patch.object(perf, "task_config_path", return_value=nullcontext("config")),
        ):
            bot = AsyncMock()
            factory.return_value.__aenter__.return_value = bot
            executor = perf.PerfGenerationExecutor(
                agent_config=None, client=None, checkout_config=None, attachment_downloader=None
            )
            analysis = {
                "schemaVersion": "perf_scenarios/1.0",
                "scenarios": [],
                "gaps": [dict(subject="order", reason="missing", action="select")],
            }
            design = {**analysis, "schemaVersion": "perf_plans/1.0", "plans": []}
            del design["scenarios"]
            cases = {**design, "schemaVersion": "perf_cases/1.0", "cases": []}
            del cases["plans"]
            api = dict(
                interfaceId="ping",
                softwareRepositoryId="test",
                configKey="ping",
                method="GET",
                fullPath="/",
                config={},
            )
            inputs = [
                dict(
                    schemaVersion="perf_analysis_input/1.0",
                    material={},
                    interfaces=[api],
                    pins=[],
                    functionalCases=[],
                ),
                dict(schemaVersion="perf_plan_input/1.0", analysis=analysis, goals=[], limits={}),
                dict(
                    schemaVersion="perf_case_input/1.0",
                    design=design,
                    analysis=analysis,
                    interfaces=[api],
                    apiCases=[],
                    envNames=[],
                ),
            ]
            for (stage, skill), src, value in zip(
                perf.SKILLS.items(), inputs, [analysis, design, cases], strict=True
            ):
                task = Task(
                    task_id="job",
                    attempt_id="attempt",
                    task_type="perf_case_generate",
                    current_stage=stage,
                    checkpoint_enabled=True,
                    config_json=json.dumps({"perfInput": {**src, "instructions": ""}}),
                    payload=TaskPayload(),
                )
                self.assertEqual(required_skills(task), [skill])
                bot.run.return_value = AgentResult(content=json.dumps(value), finish_reason="stop")
                events = []
                result = executor.execute(task, datetime.now(UTC), events.append)
                if stage == "perf_cases":
                    self.assertEqual(json.loads(result.output_yaml), cases)
                else:
                    self.assertEqual(
                        json.loads(events[0].intermediate_json_text)[perf.FIELDS[stage]], value
                    )
                    self.assertIsNone(result)

    def test_no_fake_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                perf.verify_evidence(
                    {
                        "scenarios": [
                            {"evidence": [{"kind": "code", "path": "absent", "endLine": 1}]}
                        ]
                    },
                    {"repository": Path(tmp)},
                )

    def test_pinned_evidence_must_resolve_inside_its_own_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            roots = {key: Path(tmp) / key for key in ("one", "two")}
            for root in roots.values():
                root.mkdir()
            (roots["one"] / "same.go").write_text("a\nb\n")
            (roots["two"] / "same.go").write_text("c\n")
            evidence = dict(
                kind="code", pin={"softwareRepositoryId": "one"}, path="same.go", endLine=2
            )
            output = {"scenarios": [{"evidence": [evidence]}]}
            perf.verify_evidence(output, roots)
            evidence["pin"]["softwareRepositoryId"] = "two"
            with self.assertRaisesRegex(ValueError, "行号"):
                perf.verify_evidence(output, roots)
            evidence["path"] = "../one/same.go"
            with self.assertRaisesRegex(ValueError, "不存在"):
                perf.verify_evidence(output, roots)
