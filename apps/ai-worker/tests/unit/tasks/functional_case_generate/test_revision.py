import asyncio
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from testing_agent_ai_worker.config.models import PiConfig
from testing_agent_ai_worker.models.task import Task, TaskPayload
from testing_agent_ai_worker.skill_names import TEST_POINTS_SKILL
from testing_agent_ai_worker.tasks.functional_case_generate.chain import run_functional_skill_step
from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    run_functional_detailed_case_batches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.executor import (
    FunctionalCaseExecutor,
)
from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
    OutputValidationError,
)
from tests.support.agent import FakeBot
from tests.unit.tasks.functional_case_generate.fixtures import (
    analysis,
    case,
    material,
    traceable_modules,
)

from .fixtures import excluded_points


class FunctionalRevisionTests(unittest.TestCase):
    def test_declared_removal_cannot_supply_id_to_new_case(self):
        deleted = {**case("same content", module="login"), "case_id": "retired-id"}
        existing = {**case("unchanged", module="login"), "case_id": "live-id"}
        draft = {
            "cases": [{**deleted, "case_title": "replacement"}, existing],
            "removedCases": [{"caseId": "retired-id", "reason": "业务规则已变"}],
        }
        attempts = [
            {**draft, "removedCases": [{"caseId": "another-module", "reason": "错误引用"}]},
            {**draft, "removedCases": draft["removedCases"] * 2},
            draft,
        ]
        for item in draft["cases"]:
            # The model never supplies case_id in a publishable response.
            item.pop("case_id")
        existing = {**existing, "case_id": "live-id"}

        class Bot:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def run(self, _prompt, **kwargs):
                if ":case_review:" in kwargs["session_key"]:
                    return json.dumps({"issues": []})
                return json.dumps(attempts.pop(0))

        result = asyncio.run(
            run_functional_detailed_case_batches(
                requirement_analysis_json="{}",
                case_names_json=json.dumps(excluded_points("login")),
                session_key="test",
                skill_name="skill",
                current_cases_json=json.dumps({"cases": [deleted, existing]}),
                revision_instruction="remove the obsolete rule",
                from_config=lambda **_: Bot(),
            )
        )
        replacement, unchanged = json.loads(result)["cases"]
        self.assertEqual(attempts, [])
        self.assertEqual(unchanged["case_id"], "live-id")
        self.assertNotIn(replacement["case_id"], {"retired-id", "live-id"})

    def task(self, stage):
        return Task(
            task_id="task",
            attempt_id="run",
            generate_task_id="generate",
            task_type="functional_case_generate",
            project_id="project",
            sprint_id="sprint",
            requirement_id="requirement",
            checkpoint_enabled=True,
            current_stage=stage,
            config_json=json.dumps(
                {
                    "requirementAnalysis": analysis(),
                    "caseNames": {"categories": [{"model": "login", "data": []}]},
                    "resultYaml": '{"cases":[{"case_module":"login","name":"existing case"}]}',
                    "revisionInstruction": "add error boundaries",
                }
            ),
            payload=TaskPayload(
                extra_instruction=" add error boundaries ",
                source_content=json.dumps(material(), ensure_ascii=False),
                source_type="requirement",
                source_format="requirement_understanding_json",
                source_format_version="0.2",
            ),
        )

    def with_attachment(self, stage):
        task = self.task(stage)
        config = json.loads(task.config_json)
        config["revisionAttachments"] = [{"fileId": "image-1", "filename": "login.png"}]
        task.config_json = json.dumps(config)
        return task

    def downloader(self, downloads):
        class Downloader:
            def download(self, *, task_id, workspace, attachments):
                downloads.append((task_id, attachments))
                return [
                    {
                        "fileId": "image-1",
                        "filename": "login.png",
                        "sourcePath": "/tmp/revision-attachments/image-1.png",
                        "sourceLocation": "/v1/files/image-1/download",
                    }
                ]

        return Downloader()

    def test_checkpoint_revision_passes_images_as_media(self):
        downloads, calls = [], []

        async def skill(**kwargs):
            calls.append(kwargs)
            return '{"updated":true}'

        executor = FunctionalCaseExecutor(
            agent_config=PiConfig(),
            skill_runner=skill,
            attachment_downloader=self.downloader(downloads),
        )
        task = self.with_attachment("requirement_analysis")
        task.payload.extra_instruction = "independent"
        executor.execute(task, datetime.now().astimezone(), lambda _: None)
        self.assertEqual(calls[0]["extra_instruction"], "independent")
        self.assertEqual(downloads[0][0], "task")
        self.assertEqual(calls[0]["media"], ["/tmp/revision-attachments/image-1.png"])
        self.assertIn("【本轮优化依据图片】", calls[0]["input_text"])
        self.assertIn("login.png", calls[0]["input_text"])

    def test_final_revision_passes_images_to_detailed_batches(self):
        downloads, calls = [], []

        async def batches(**kwargs):
            calls.append(kwargs)
            return '{"cases":[{"name":"revised"}]}'

        executor = FunctionalCaseExecutor(
            agent_config=PiConfig(),
            detailed_batch_runner=batches,
            skill_runner=AsyncMock(side_effect=AssertionError("must not rerun upstream")),
            attachment_downloader=self.downloader(downloads),
        )
        executor.execute(
            self.with_attachment("detailed_cases"),
            datetime.now().astimezone(),
            lambda _: None,
        )
        self.assertEqual(calls[0]["media"], ["/tmp/revision-attachments/image-1.png"])
        self.assertIn("login.png", calls[0]["revision_instruction"])
        self.assertEqual(calls[0]["extra_instruction"], "")

    def test_checkpoint_revision_uses_current_output_and_clears_instruction(self):
        for stage, expected in [
            ("requirement_analysis", "test_scope_impact_risk"),
            ("case_names", "login"),
        ]:
            with self.subTest(stage=stage):
                calls, progress = [], []

                async def skill(**kwargs):
                    calls.append(kwargs)
                    return '{"updated":true}'

                executor = FunctionalCaseExecutor(
                    agent_config=PiConfig(),
                    skill_runner=skill,
                    attachment_downloader=self.downloader([]),
                )
                task = self.with_attachment(stage)
                if stage == "case_names":
                    config = json.loads(task.config_json)
                    config["caseNames"] = traceable_modules("login")
                    config["caseNames"]["testPoints"][0]["confirmedCriteria"] = {
                        "expectedResult": "展示首页"
                    }
                    task.config_json = json.dumps(config)
                result = executor.execute(task, datetime.now().astimezone(), progress.append)
                self.assertIsNone(result)
                self.assertEqual(calls[0]["media"], ["/tmp/revision-attachments/image-1.png"])
                self.assertIn("readable_requirement_material", calls[0]["input_text"])
                self.assertEqual(calls[0]["extra_instruction"], "")
                if stage == "case_names":
                    revision = calls[0]["point_revision"]
                    self.assertEqual(revision["instruction"], "add error boundaries")
                    self.assertEqual(revision["previous"], config["caseNames"])
                    self.assertIn("login.png", revision["attachment_note"])
                    for marker in ("【当前阶段产物】", "login.png", "add error boundaries"):
                        self.assertNotIn(marker, calls[0]["input_text"])
                else:
                    self.assertIn(expected, calls[0]["input_text"])
                    self.assertIn("login.png", calls[0]["input_text"])
                    self.assertEqual(calls[0]["input_text"].count("add error boundaries"), 1)
                self.assertEqual(progress[0].stage_status, "waiting_review")
                self.assertEqual(progress[0].current_stage, stage)
                self.assertNotIn(
                    "revisionInstruction", json.loads(progress[0].intermediate_json_text)
                )

    def test_point_revision_isolated_from_correction_and_patch_repair(self):
        task = self.task("case_names")
        old = traceable_modules("账户", "验证", "权限")
        a, b, c = old["testPoints"]
        a["title"] = "旧版登录目标"
        task.config_json = json.dumps(
            dict(
                json.loads(task.config_json),
                caseNames=old,
                revisionInstruction="只修订 P1 的登录边界",
            )
        )
        task.payload.extra_instruction = "核对冻结规则"
        updated = dict(a, title="验证登录边界")
        fixed = dict(b, title="验证验证码超时")
        issue = dict(
            kind="unsupported",
            targetType="testPoint",
            targetId=b["id"],
            issue="验证码条件不完整",
            suggestion="补齐超时条件",
            **{k: v for k, v in b.items() if k.endswith("Ids")},
        )
        corrections = []
        progress = []

        def respond(prompt):
            phase = bot.calls[-1]["session_key"]
            if ":audit-" in phase:
                return json.dumps({"issues": [issue] if ":audit-0-basis-" in phase else []})
            if ":correct-" in phase:
                corrections.append(prompt)
                return json.dumps(
                    dict(
                        old,
                        testPoints=[dict(a, title="误改登录目标"), fixed]
                        if len(corrections) == 1
                        else [fixed],
                    )
                )
            return json.dumps(dict(old, testPoints=[updated, b, c]))

        bot = FakeBot(respond)
        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "skills" / TEST_POINTS_SKILL / "references"
            ref.mkdir(parents=True)
            for name in ("design-audit.md", "independent-review.md"):
                (ref / name).write_text("审查规则")

            async def skill(**kwargs):
                kwargs["workspace"] = tmp
                return await run_functional_skill_step(**kwargs, from_config=lambda **_: bot)

            FunctionalCaseExecutor(agent_config=PiConfig(), skill_runner=skill).execute(
                task, datetime.now().astimezone(), progress.append
            )
        initial = bot.calls[0]["message"]
        for marker in (
            "旧版登录目标",
            "【当前阶段产物】",
            "【本轮优化要求】",
            "请输出优化后的完整阶段产物",
        ):
            self.assertIn(marker, initial)
            for prompt in corrections:
                self.assertNotIn(marker, prompt)
        self.assertIn("只修订 P1 的登录边界", initial)
        self.assertIn("核对冻结规则", corrections[0])
        self.assertEqual(len(corrections), 2)
        self.assertIn("自动修订须原样保留未被意见指向的测试点：P1", corrections[1])
        self.assertNotIn("返回本阶段完整 JSON", corrections[1])
        self.assertIn(
            "不要返回全量测试点", corrections[1].split("原样保留未被意见指向的测试点：P1")[-1]
        )
        result = json.loads(progress[-1].intermediate_json_text)["caseNames"]
        self.assertEqual(result["testPoints"], [updated, fixed, c])
        self.assertEqual(result["reviewStatus"], "independent_reviewed")

    def test_final_revision_uses_current_cases_and_clears_instruction(self):
        calls = []

        async def batches(**kwargs):
            calls.append(kwargs)
            return '{"cases":[{"name":"revised"}]}'

        executor = FunctionalCaseExecutor(
            agent_config=PiConfig(),
            detailed_batch_runner=batches,
            skill_runner=AsyncMock(side_effect=AssertionError("must not rerun upstream")),
        )
        result = executor.execute(
            self.task("detailed_cases"),
            datetime.now().astimezone(),
            lambda _: None,
        )
        self.assertIn("existing case", calls[0]["current_cases_json"])
        self.assertEqual(calls[0]["revision_instruction"], "add error boundaries")
        self.assertEqual(result.status, "success")
        self.assertNotIn("revisionInstruction", json.loads(result.intermediate_json_text))
        self.assertNotIn("resultYaml", json.loads(result.intermediate_json_text))
        self.assertIn("revised", result.output_yaml)

    def test_detailed_batches_receive_only_their_current_module(self):
        calls = []

        class Bot:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def run(self, message, **kwargs):
                if ":case_review:" in kwargs["session_key"]:
                    return json.dumps({"issues": []})
                calls.append(message)
                return SimpleNamespace(
                    content=json.dumps({"cases": [case(f"revised-{len(calls)}")]})
                )

        result = asyncio.run(
            run_functional_detailed_case_batches(
                source_text=json.dumps({"effectiveDecisions": [{"id": "old"}]}),
                requirement_analysis_json=json.dumps(
                    {
                        "testObjects": [
                            {
                                "id": "obj",
                                "basisStatus": "confirmed",
                                "description": "本轮询接口每分钟刷新一次",
                            }
                        ]
                    },
                    ensure_ascii=False,
                ),
                case_names_json=json.dumps(excluded_points("login", "checkout")),
                session_key="session",
                skill_name="mtx-generate-solution-test-cases",
                current_cases_json=json.dumps(
                    {
                        "cases": [
                            {"case_module": "login", "name": "login-existing"},
                            {"module": "checkout", "name": "checkout-existing"},
                            {"module": "manually-added", "name": "manual-existing"},
                        ]
                    }
                ),
                extra_instruction=" add errors ",
                revision_instruction="add errors",
                from_config=lambda **kwargs: Bot(),
            )
        )
        existing_cases = {"login-existing", "checkout-existing", "manual-existing"}
        for call in calls:
            present = {name for name in existing_cases if name in call}
            self.assertEqual(len(present), 1, call)
            self.assertEqual(call.count("add errors"), 1)
            self.assertNotIn("confirmed_scope", call)
            self.assertEqual(call.count("本轮询接口每分钟刷新一次"), 1)
        self.assertEqual(len(json.loads(result)["cases"]), 3)

    def run_revision(self, answers):
        """Drive the real batch runner over two current cases; the model answers in order."""
        calls = []
        previous = [
            {"case_id": "case-a", **case("验证登录成功", "login")},
            {"case_id": "case-b", **case("验证登录失败", "login")},
        ]

        class Bot:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def run(self, message, **kwargs):
                calls.append(message)
                answer = answers[min(len(calls), len(answers)) - 1]
                return SimpleNamespace(content=json.dumps(answer, ensure_ascii=False))

        result = asyncio.run(
            run_functional_detailed_case_batches(
                requirement_analysis_json='{"purpose":"original"}',
                case_names_json=json.dumps(excluded_points("login")),
                session_key="session",
                skill_name="mtx-generate-solution-test-cases",
                current_cases_json=json.dumps({"cases": previous}, ensure_ascii=False),
                extra_instruction=" add errors ",
                revision_instruction="add errors",
                from_config=lambda **kwargs: Bot(),
            )
        )
        return json.loads(result)["cases"], calls, previous

    def test_revision_repairs_a_case_dropped_without_being_declared(self):
        cases, calls, previous = self.run_revision(
            [
                {"cases": [case("验证登录失败", "login")]},
                {"cases": [case("验证登录成功", "login"), case("验证登录失败", "login")]},
            ]
        )

        self.assertEqual(len(calls), 2)
        self.assertIn("未保留也未声明删除的当前用例：验证登录成功（case-a）", calls[1])
        self.assertIn("removedCases", calls[0])
        self.assertEqual(calls[0].count("add errors"), 1)
        # Both cases survive and keep the identity the platform issued before.
        self.assertEqual(
            sorted((item["case_id"], item["case_title"]) for item in cases),
            sorted((item["case_id"], item["case_title"]) for item in previous),
        )

    def test_revision_that_keeps_dropping_a_case_fails_instead_of_losing_it(self):
        with self.assertRaises(OutputValidationError) as caught:
            self.run_revision([{"cases": [case("验证登录失败", "login")]}])

        message = str(caught.exception)
        self.assertIn("detailed_cases/login 修订未通过校验", message)
        self.assertIn("验证登录成功（case-a）", message)

    def test_revision_may_remove_a_case_it_declares_with_a_reason(self):
        cases, calls, _previous = self.run_revision(
            [
                {
                    "cases": [case("验证登录失败", "login")],
                    "removedCases": [{"caseId": "case-a", "reason": "对应需求已取消"}],
                }
            ]
        )

        self.assertEqual(len(calls), 1)
        self.assertEqual([item["case_id"] for item in cases], ["case-b"])

    def test_revision_summary_reports_how_many_cases_were_removed(self):
        async def batches(**kwargs):
            return json.dumps({"cases": [{"case_id": "case-b", **case("验证登录失败", "login")}]})

        task = self.task("detailed_cases")
        config = json.loads(task.config_json)
        config["resultYaml"] = json.dumps(
            {
                "cases": [
                    {"case_id": "case-a", **case("验证登录成功")},
                    {"case_id": "case-b", **case("验证登录失败")},
                ]
            },
            ensure_ascii=False,
        )
        task.config_json = json.dumps(config, ensure_ascii=False)
        result = FunctionalCaseExecutor(
            agent_config=PiConfig(),
            detailed_batch_runner=batches,
            skill_runner=AsyncMock(side_effect=AssertionError("must not rerun upstream")),
        ).execute(task, datetime.now().astimezone(), lambda _: None)

        summary = json.loads(result.result_summary_json)
        self.assertEqual(summary["caseCount"], 1)
        self.assertEqual(summary["removedCaseCount"], 1)
