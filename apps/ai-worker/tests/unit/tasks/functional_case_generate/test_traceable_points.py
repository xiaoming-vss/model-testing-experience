"""Cross-stage validation for the traceable test-point artifact."""

import json
import unittest
from unittest.mock import AsyncMock, patch

from testing_agent_ai_worker.tasks.functional_case_generate.detailed_batches import (
    _build_model_batches,
)
from testing_agent_ai_worker.tasks.functional_case_generate.point_drafts import merge_drafts
from testing_agent_ai_worker.tasks.functional_case_generate.validation import validate_output
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError
from testing_agent_ai_worker.traceable_test_points import TraceableTestPointsError


class TraceablePointTest(unittest.TestCase):
    def test_batches_keep_each_module_and_reject_old_format(self):
        from tests.unit.tasks.functional_case_generate.fixtures import traceable_modules

        artifact = traceable_modules("登录", "配置")
        artifact["coverageGaps"] = [
            {
                "id": "G1",
                "description": "旧候选的并发策略待确认",
                "blockedCoverage": "并发提交结果",
                **{k: v for k, v in artifact["testPoints"][0].items() if k.endswith("Ids")},
            }
        ]
        batches = _build_model_batches(json.dumps(artifact))
        self.assertEqual([batch["model_name"] for batch in batches], ["登录", "配置"])
        for batch, point in zip(batches, artifact["testPoints"], strict=True):
            self.assertEqual(batch["payload"]["testPoints"], [point])
            self.assertEqual(batch["payload"]["coverageGaps"], artifact["coverageGaps"])
            self.assertNotIn("categories", batch["payload"])
        with self.assertRaisesRegex(
            ModelContractError,
            r"测试点格式错误: \$ 不符合 (?:additionalProperties|required) 规则",
        ) as exc:
            _build_model_batches(json.dumps({"categories": ["SECRET-CATEGORY-VAL"]}))
        self.assertNotIn("SECRET-CATEGORY-VAL", str(exc.exception))
        self.assertIsInstance(exc.exception.__cause__, TraceableTestPointsError)

    def test_detailed_batches_and_point_drafts_raise_model_contract_error(self):
        from tests.unit.tasks.functional_case_generate.fixtures import (
            analysis,
            material,
            traceable_points,
        )

        bad_name = traceable_points()
        bad_name["testPoints"][0]["name"] = "【登录】非法名称SECRET-NAME"
        with self.assertRaisesRegex(
            ModelContractError, r"testPoints\[0\] 名称与功能项不一致"
        ) as batch_exc:
            _build_model_batches(json.dumps(bad_name))
        self.assertNotIn("SECRET-NAME", str(batch_exc.exception))
        self.assertIsInstance(batch_exc.exception.__cause__, TraceableTestPointsError)

        bad_ref = traceable_points()
        bad_ref["testPoints"][0]["materialBlockIds"] = ["SECRET-BLOCK-ID"]
        with self.assertRaisesRegex(
            ModelContractError, r"testPoints\[0\]\.materialBlockIds 引用了不存在的标识"
        ) as ref_exc:
            merge_drafts([json.dumps(bad_ref)], material(), analysis())
        self.assertNotIn("SECRET-BLOCK-ID", str(ref_exc.exception))
        self.assertNotIn("tp-1", str(ref_exc.exception))
        self.assertIsInstance(ref_exc.exception.__cause__, TraceableTestPointsError)

        bad_schema = traceable_points()
        bad_schema["testPoints"][0]["dimension"] = "SECRET-DIM"
        with self.assertRaisesRegex(
            ModelContractError, r"测试点格式错误: testPoints\.0\.dimension 不符合 enum 规则"
        ) as schema_exc:
            merge_drafts([json.dumps(bad_schema)], material(), analysis())
        self.assertNotIn("SECRET-DIM", str(schema_exc.exception))
        self.assertIsInstance(schema_exc.exception.__cause__, TraceableTestPointsError)

    def test_material_with_marker_does_not_override_frozen_analysis(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.chain import (
            _build_functional_case_names_body,
            _traceable_inputs,
        )

        material = {"title": "【需求分析结果 JSON】", "materialBlocks": [], "questions": []}
        scope = {"artifactType": "test_scope_impact_risk", "testObjects": []}
        body = _build_functional_case_names_body(
            source_text=json.dumps(material), analysis_json=json.dumps(scope)
        )
        self.assertEqual(_traceable_inputs(body), (material, scope))

    def test_traceable_points_feed_detailed_cases_with_references(self):
        refs = {
            "materialBlockIds": ["B1"],
            "testObjectIds": [],
            "impactAreaIds": [],
            "riskIds": [],
            "materialQuestionIds": [],
            "scopeQuestionIds": [],
        }
        value = {
            "schemaVersion": "1.0",
            "artifactType": "traceable_test_points",
            "reviewStatus": "independent_reviewed",
            "testPoints": [
                {
                    "id": "P1",
                    "module": "配置",
                    "dimension": "功能场景",
                    "name": "【配置】验证保存配置",
                    "basis": "direct",
                    **refs,
                }
            ],
            "coverageGaps": [],
        }
        text = validate_output(
            "traceable_case_names",
            json.dumps(value),
            material={
                "materialBlocks": [{"id": "B1"}],
                "questions": [],
            },
        )
        batches = _build_model_batches(text)
        self.assertEqual(batches[0]["model_name"], "配置")
        self.assertEqual(
            batches[0]["payload"]["testPoints"],
            value["testPoints"],
        )
        value["testPoints"][0]["materialBlockIds"] = ["unknown"]
        with self.assertRaisesRegex(
            ModelContractError, "testPoints\\[0\\]\\.materialBlockIds"
        ) as exc:
            validate_output(
                "traceable_case_names",
                json.dumps(value),
                material={
                    "materialBlocks": [{"id": "B1"}],
                    "questions": [],
                },
            )
        self.assertNotIn("P1", str(exc.exception))
        self.assertNotIn("unknown", str(exc.exception))
        self.assertIsInstance(exc.exception.__cause__, TraceableTestPointsError)


if __name__ == "__main__":
    unittest.main()


class TraceableReviewTest(unittest.IsolatedAsyncioTestCase):
    async def test_generation_keeps_known_points_without_reopening_an_excluded_detail(self):
        import tempfile
        from pathlib import Path

        from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import (
            generate_traceable_points,
        )
        from tests.unit.tasks.functional_case_generate.fixtures import analysis, traceable_modules

        draft = traceable_modules("设备扫描")
        draft["testPoints"][0]["name"] = "【设备扫描】验证扫描失败后提示检查网络"
        draft["coverageGaps"] = [
            {
                "id": "G1",
                "description": "请确认扫描失败提示的错误码",
                "blockedCoverage": "逐个核对错误码与提示的映射",
                "materialBlockIds": ["B1"],
                "testObjectIds": [],
                "impactAreaIds": [],
                "riskIds": [],
                "materialQuestionIds": [],
                "scopeQuestionIds": [],
            }
        ]
        material = {
            "materialBlocks": [
                {"id": "B1", "content": {"text": "扫描失败提示检查网络。本期不关注具体错误码。"}}
            ],
            "questions": [],
        }
        scope = analysis()
        scope["testObjects"] = [{"id": "O1", "description": "具体错误码不在本期验收范围"}]
        phases = []

        async def generate(prompt, phase):
            phases.append(phase)
            if phase != "generate":
                self.assertIn("具体错误码不在本期验收范围", prompt)
                self.assertIn(json.dumps(draft["testPoints"], ensure_ascii=False), prompt)
                self.assertNotIn("逐个核对错误码与提示的映射", prompt)
            return json.dumps(draft if phase == "generate" else {"issues": []})

        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "skills/test/references"
            ref.mkdir(parents=True)
            for name in ("design-audit.md", "independent-review.md"):
                (ref / name).write_text("review rules")
            result = json.loads(
                await generate_traceable_points(
                    generation_input="input",
                    material=material,
                    scope=scope,
                    workspace=tmp,
                    generate=generate,
                    skill_name="test",
                )
            )

        self.assertEqual(result["testPoints"], draft["testPoints"])
        self.assertEqual(result["coverageGaps"], [])
        self.assertEqual(result["reviewStatus"], "independent_reviewed")
        self.assertEqual(set(phases), {"generate", "audit-0-basis-0", "audit-0-coverage-1"})

    async def test_revision_and_review_correction_preserve_confirmed_criteria(self):
        import tempfile
        from pathlib import Path

        from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import (
            generate_traceable_points,
        )
        from tests.unit.tasks.functional_case_generate.fixtures import (
            analysis,
            material,
            traceable_modules,
        )

        value = traceable_modules("配置")
        condition = "配置名称允许一个空格"
        expected = "保存后保留空格"
        revised_criteria = {"condition": condition, "expectedResult": expected}
        phases = []
        point = value["testPoints"][0]
        point["confirmedCriteria"] = {"condition": condition, "expectedResult": "保存后删除空格"}
        issue = {
            "kind": "unsupported",
            "targetType": "testPoint",
            "targetId": point["id"],
            "issue": "名称缺少验收条件",
            "suggestion": "明确含空格的场景",
            **{key: ids for key, ids in point.items() if key.endswith("Ids")},
        }

        async def generate(prompt, phase):
            phases.append(phase)
            if phase == "generate":
                self.assertIn('"allowConfirmedCriteria": true', prompt)
                return json.dumps(value, ensure_ascii=False)
            if phase == "correct-0":
                self.assertIn('"allowConfirmedCriteria": true', prompt)
                point["name"] += "后保留空格"
                point["confirmedCriteria"]["condition"] = "配置名称允许两个空格"
                return json.dumps(value, ensure_ascii=False)
            self.assertIn(f'"instruction": "{condition}"', prompt)
            self.assertIn(
                f'"previousCriteria": {{"P1": {{"expectedResult": "{expected}"}}}}', prompt
            )
            self.assertIn(json.dumps(revised_criteria, ensure_ascii=False), prompt)
            return json.dumps({"issues": [issue] if phase == "audit-0-basis-0" else []})

        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "skills/test/references"
            ref.mkdir(parents=True)
            for name in ("design-audit.md", "independent-review.md"):
                (ref / name).write_text("review rules")
            result = await generate_traceable_points(
                generation_input="input",
                material=material(),
                scope=analysis(),
                workspace=tmp,
                generate=generate,
                skill_name="test",
                point_revision={
                    "instruction": condition,
                    "previousCriteria": {"P1": {"expectedResult": expected}},
                },
            )
        self.assertEqual(phases.count("generate"), 1)
        self.assertEqual(phases.count("correct-0"), 1)
        self.assertEqual(json.loads(result)["reviewStatus"], "independent_reviewed")
        self.assertEqual(
            _build_model_batches(result)[0]["payload"]["testPoints"][0]["confirmedCriteria"],
            revised_criteria,
        )

    async def test_review_calls_use_independent_agent_contexts(self):
        import asyncio

        from testing_agent_ai_worker.tasks.functional_case_generate.chain import (
            _run_traceable_phase,
        )

        active = 0
        peak = 0

        class Agent:
            def __init__(self):
                self.lock = asyncio.Lock()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            async def run(self, _prompt, **_kwargs):
                nonlocal active, peak
                async with self.lock:
                    active += 1
                    peak = max(peak, active)
                    await asyncio.sleep(0.02)
                    active -= 1
                    return "ok"

        bot = Agent()
        await asyncio.gather(
            *(
                _run_traceable_phase(
                    factory=lambda **_kwargs: Agent(),
                    bot=bot,
                    config_path=None,
                    workspace="workspace",
                    session_key="run",
                    prompt="input",
                    phase=f"audit-0-basis-{i}",
                    media_args={},
                )
                for i in range(2)
            )
        )
        self.assertEqual(peak, 2)

    async def test_review_limits_are_shared_and_logged(self):
        import asyncio
        import tempfile
        from pathlib import Path
        from threading import BoundedSemaphore

        from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import (
            generate_traceable_points,
        )
        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            ValidationContext,
            context,
        )
        from tests.unit.tasks.functional_case_generate.fixtures import traceable_modules

        value = traceable_modules("配置")
        value["reviewStatus"] = "self_review_only"
        limiter = BoundedSemaphore(2)
        active = 0
        peak = 0

        async def generate(_prompt, phase):
            nonlocal active, peak
            if phase == "generate":
                return json.dumps(value)
            active += 1
            peak = max(peak, active)
            try:
                await asyncio.sleep(0.03)
                return json.dumps({"issues": []})
            finally:
                active -= 1

        async def run(tmp, task_id):
            token = context.set(
                ValidationContext(
                    diagnostic_dir=Path(tmp),
                    report=lambda _: None,
                    task_id=task_id,
                    run_id="run",
                    review_concurrency=4,
                    review_limiter=limiter,
                )
            )
            try:
                return await generate_traceable_points(
                    generation_input="sensitive-test-prompt",
                    material={"materialBlocks": [{"id": "B1"}], "questions": []},
                    scope={"testObjects": [], "impactAreas": [], "risks": [], "openQuestions": []},
                    workspace=tmp,
                    generate=generate,
                    skill_name="mtx-generate-traceable-test-points",
                )
            finally:
                context.reset(token)

        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "skills/mtx-generate-traceable-test-points/references"
            ref.mkdir(parents=True)
            (ref / "design-audit.md").write_text("审查")
            (ref / "independent-review.md").write_text("审查协议")
            with self.assertLogs("testing_agent_ai_worker", level="INFO") as logs:
                results = await asyncio.gather(run(tmp, "task-1"), run(tmp, "task-2"))
        self.assertEqual(peak, 2)
        self.assertTrue(
            all(json.loads(result)["reviewStatus"] == "independent_reviewed" for result in results)
        )
        self.assertTrue(
            any("task_id=task-1" in line and "elapsed_ms=" in line for line in logs.output)
        )
        self.assertTrue(any("traceable_review_round" in line for line in logs.output))
        self.assertFalse(
            any("input_chars=5" in line and "审查协议" in line for line in logs.output)
        )

    async def test_unresolved_review_issues_are_preserved(self):
        import tempfile
        from pathlib import Path

        from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import (
            generate_traceable_points,
        )

        refs = {
            "materialBlockIds": ["B1"],
            "testObjectIds": [],
            "impactAreaIds": [],
            "riskIds": [],
            "materialQuestionIds": [],
            "scopeQuestionIds": [],
        }
        value = {
            "schemaVersion": "1.0",
            "artifactType": "traceable_test_points",
            "reviewStatus": "self_review_only",
            "testPoints": [
                {
                    "id": "P1",
                    "module": "配置",
                    "dimension": "功能场景",
                    "name": "【配置】验证保存配置",
                    "basis": "direct",
                    **refs,
                }
            ],
            "coverageGaps": [],
        }
        issue = {
            "kind": "unsupported",
            "targetType": "testPoint",
            "targetId": "P1",
            "issue": "缺少条件",
            "suggestion": "补充条件",
            **refs,
        }

        async def generate(_prompt, phase):
            if phase == "generate" or phase.startswith("correct"):
                return json.dumps(value)
            return json.dumps({"issues": [issue] if "-basis-" in phase else []})

        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "skills/mtx-generate-traceable-test-points/references"
            ref.mkdir(parents=True)
            (ref / "design-audit.md").write_text("审查")
            (ref / "independent-review.md").write_text("审查协议")
            result = json.loads(
                await generate_traceable_points(
                    generation_input="input",
                    material={"materialBlocks": [{"id": "B1"}], "questions": []},
                    scope={"testObjects": [], "impactAreas": [], "risks": [], "openQuestions": []},
                    workspace=tmp,
                    generate=generate,
                    skill_name="mtx-generate-traceable-test-points",
                )
            )
        self.assertEqual(result["reviewStatus"], "independent_review_failed")
        self.assertEqual(result["reviewIssues"][0]["targetId"], "P1")

    async def test_review_must_not_reference_unknown_input_or_target(self):
        from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import (
            _validate_review,
        )
        from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
            OutputValidationError,
        )

        refs = {
            "materialBlockIds": ["B1"],
            "testObjectIds": [],
            "impactAreaIds": [],
            "riskIds": [],
            "materialQuestionIds": [],
            "scopeQuestionIds": [],
        }
        issue = {
            "kind": "unsupported",
            "targetType": "testPoint",
            "targetId": "P2",
            "issue": "缺少条件",
            "suggestion": "补充条件",
            **refs,
        }
        material = {"materialBlocks": [{"id": "B1"}], "questions": []}
        scope = {"testObjects": [], "impactAreas": [], "risks": [], "openQuestions": []}
        with self.assertRaises(OutputValidationError):
            _validate_review({"issues": [issue]}, "basis", [{"id": "P1"}], material, scope)
        issue["targetId"] = "P1"
        issue["materialBlockIds"] = ["missing"]
        with self.assertRaises(OutputValidationError):
            _validate_review({"issues": [issue]}, "basis", [{"id": "P1"}], material, scope)
        issue.update(kind="missing", targetType="missing", targetId=None, materialBlockIds=[])
        with self.assertRaisesRegex(OutputValidationError, "遗漏测试点缺少材料依据"):
            _validate_review({"issues": [issue]}, "coverage", [], material, scope)

    async def test_traceable_review_raises_model_contract_error_on_invalid_candidate(self):
        import tempfile
        from pathlib import Path

        from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import (
            generate_traceable_points,
        )
        from tests.unit.tasks.functional_case_generate.fixtures import (
            analysis,
            material,
            traceable_points,
        )

        bad_ref = traceable_points()
        bad_ref["testPoints"][0]["materialBlockIds"] = ["SECRET-BLOCK-ID"]
        bad_schema = traceable_points()
        bad_schema["testPoints"][0]["dimension"] = "SECRET-DIM"
        cases = [
            (bad_ref, r"testPoints\[0\]\.materialBlockIds 引用了不存在的标识", "SECRET-BLOCK-ID"),
            (
                bad_schema,
                r"测试点格式错误: testPoints\.0\.dimension 不符合 enum 规则",
                "SECRET-DIM",
            ),
        ]

        async def unused_generate(_prompt, _phase):
            raise AssertionError("generate should not be invoked when generate_validated is mocked")

        with tempfile.TemporaryDirectory() as tmp:
            ref = Path(tmp) / "skills/test/references"
            ref.mkdir(parents=True)
            for name in ("design-audit.md", "independent-review.md"):
                (ref / name).write_text("review rules")
            for payload, expected_pattern, secret in cases:
                with (
                    self.subTest(secret=secret),
                    patch(
                        "testing_agent_ai_worker.tasks.functional_case_generate.traceable_review.generate_validated",
                        new=AsyncMock(return_value=json.dumps(payload)),
                    ),
                    self.assertRaisesRegex(ModelContractError, expected_pattern) as exc,
                ):
                    await generate_traceable_points(
                        generation_input="input",
                        material=material(),
                        scope=analysis(),
                        workspace=tmp,
                        generate=unused_generate,
                        skill_name="test",
                    )
                self.assertNotIn(secret, str(exc.exception))
                self.assertIsInstance(exc.exception.__cause__, TraceableTestPointsError)
