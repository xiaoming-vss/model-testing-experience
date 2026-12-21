import hashlib
import json
import tempfile
import unittest
from unittest.mock import Mock

from testing_agent_ai_worker.agent.paths import resolve_task_workspace
from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.models.task import Task, TaskPayload
from testing_agent_ai_worker.platform.skills import SkillPreparer, required_skills


class SkillTests(unittest.TestCase):
    def task(self, *, metadata=None, **kwargs):
        return Task(
            task_id="task",
            project_id="project",
            payload=TaskPayload(document_type="word", metadata=metadata or {}),
            **kwargs,
        )

    def test_requirement_and_functional_stages_fetch_only_the_matching_skill(self):
        stages = (
            ("requirement_analysis", "requirement_review", "mtx-review-requirement"),
            ("requirement_analysis", "extracting_text", "mtx-organize-requirement-material"),
            (
                "requirement_analysis",
                "historical_requirement_relations",
                "mtx-analyze-historical-requirement-relations",
            ),
            (
                "requirement_analysis",
                "historical_test_case_verification",
                "mtx-verify-historical-test-cases",
            ),
            (
                "functional_case_generate",
                "requirement_analysis",
                "mtx-analyze-functional-requirements",
            ),
            ("functional_case_generate", "case_names", "mtx-generate-traceable-test-points"),
            ("functional_case_generate", "detailed_cases", "mtx-generate-solution-test-cases"),
            ("functional_case_generate", "relation_analysis", "mtx-analyze-test-case-relations"),
        )
        for kind, stage, expected in stages:
            with self.subTest(stage=stage):
                task = self.task(task_type=kind, checkpoint_enabled=True, current_stage=stage)
                self.assertEqual(
                    required_skills(task),
                    [
                        "mtx-plan-functional-case-generation",
                        expected,
                        "mtx-review-functional-test-cases",
                    ]
                    if stage == "detailed_cases"
                    else [expected],
                )

    def test_feedback_skill_follows_consuming_stages_and_skips_review_drafts(self):
        config = {"adoptedFeedback": [{"stage": "case_names", "text": "反馈"}]}
        for kind, stage, needed in (
            ("requirement_analysis", "extracting_text", True),
            ("requirement_analysis", "requirement_review", False),
            ("functional_case_generate", "requirement_analysis", True),
            ("functional_case_generate", "case_names", True),
            ("functional_case_generate", "detailed_cases", True),
            ("functional_case_generate", "relation_analysis", False),
        ):
            task = self.task(
                task_type=kind,
                checkpoint_enabled=True,
                current_stage=stage,
                config_json=json.dumps(config),
            )
            self.assertEqual("mtx-resolve-adopted-feedback" in required_skills(task), needed)
            if stage == "detailed_cases":
                task.config_json = json.dumps({**config, "reviewDraft": {"cases": [{}]}})
                self.assertNotIn("mtx-resolve-adopted-feedback", required_skills(task))

    def test_invalid_functional_snapshots_do_not_fetch_skills(self):
        client = Mock()
        root = self.enterContext(tempfile.TemporaryDirectory())
        prepare = SkillPreparer(client, PiConfig(runtime_root=root), "worker")
        for checkpoint, stage in ((False, "relation_analysis"), (True, ""), (True, "generate")):
            with self.subTest(checkpoint=checkpoint, stage=stage):
                task = self.task(
                    task_type="functional_case_generate",
                    checkpoint_enabled=checkpoint,
                    current_stage=stage,
                )
                with self.assertRaisesRegex(UserFacingError, "有效阶段及人工审核"):
                    prepare(task)
        self.assertEqual(client.mock_calls, [])

    def test_history_planning_is_loaded_only_for_detailed_generation_without_revision(self):
        task = self.task(
            task_type="functional_case_generate",
            checkpoint_enabled=True,
            current_stage="detailed_cases",
        )
        for revision, expected in (
            (
                "",
                [
                    "mtx-plan-functional-case-generation",
                    "mtx-generate-solution-test-cases",
                    "mtx-review-functional-test-cases",
                ],
            ),
            ("优化覆盖", ["mtx-generate-solution-test-cases", "mtx-review-functional-test-cases"]),
        ):
            with self.subTest(revision=revision):
                task.config_json = json.dumps(
                    {
                        "historyCasePlanning": {
                            "verification": {"findings": []},
                            "input": {"cases": []},
                        },
                        "revisionInstruction": revision,
                    }
                )
                self.assertEqual(required_skills(task), expected)

    def test_auxiliary_task_skills(self):
        self.assertEqual(
            ["code-risk-analysis"], required_skills(self.task(task_type="code_risk_analysis"))
        )
        self.assertEqual(
            ["mtx-repository-profile-analysis"],
            required_skills(self.task(task_type="repository_profile")),
        )

    def ui_yaml_task(self):
        return self.task(
            task_type="ui_case_generate",
            checkpoint_enabled=True,
            current_stage="ui_yaml",
            metadata={"uiWorkflowVersion": "ui_three_stage/1.0"},
        )

    def test_fresh_download_replaces_removed_files_and_preserves_other_task(self):
        with tempfile.TemporaryDirectory() as temp:
            config = PiConfig(runtime_root=temp)
            task = self.ui_yaml_task()
            client = Mock()
            data = b"# skill"
            entry = {
                "path": "SKILL.md",
                "fileId": "id",
                "size": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
            }
            client.get.return_value = {"files": [entry]}
            client.get_signed_file_bytes.return_value = data
            prepare = SkillPreparer(client, config, "worker")
            prepare(task)
            skill = resolve_task_workspace(config, task) / "skills" / "mtx-generate-ui-test-case"
            self.assertEqual((skill / "SKILL.md").read_bytes(), data)
            (skill / "old.txt").write_text("old")
            other = task.model_copy(update={"task_id": "other"})
            other_workspace = resolve_task_workspace(config, other)
            other_workspace.mkdir(parents=True)
            (other_workspace / "keep").write_text("keep")
            prepare(task)
            self.assertFalse((skill / "old.txt").exists())
            self.assertEqual((other_workspace / "keep").read_text(), "keep")
            self.assertIn("workerId=worker", client.get.call_args.args[0])

    def test_bad_download_aborts_before_replacing_skill_directory(self):
        with tempfile.TemporaryDirectory() as temp:
            config = PiConfig(runtime_root=temp)
            task = self.ui_yaml_task()
            client = Mock()
            client.get.return_value = {
                "files": [{"path": "SKILL.md", "fileId": "id", "size": 5, "sha256": "0" * 64}]
            }
            client.get_signed_file_bytes.return_value = b"bad"
            with self.assertRaisesRegex(ValueError, "校验失败"):
                SkillPreparer(client, config, "worker")(task)
            self.assertFalse((resolve_task_workspace(config, task) / "skills").exists())

    def test_path_traversal_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            client = Mock()
            client.get.return_value = {"files": [{"path": "../escape", "size": 1}]}
            with self.assertRaisesRegex(ValueError, "路径"):
                SkillPreparer(client, PiConfig(runtime_root=temp), "w")(self.ui_yaml_task())
            client.get_signed_file_bytes.assert_not_called()


if __name__ == "__main__":
    unittest.main()
