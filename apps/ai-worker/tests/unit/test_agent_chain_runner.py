import json
import tempfile
import unittest
from pathlib import Path
from uuid import UUID

import yaml

from testing_agent_ai_worker.tasks.functional_case_generate.chain import run_functional_chain
from tests.support.agent import FakeFactory
from tests.unit.tasks.functional_case_generate.fixtures import (
    analysis,
    case,
    material,
    traceable_points,
)


class PiChainRunnerTests(unittest.IsolatedAsyncioTestCase):
    async def test_run_functional_chain_uses_independent_audit_session(self) -> None:
        workspace = self.enterContext(tempfile.TemporaryDirectory())
        ref = Path(workspace) / "skills/mtx-generate-traceable-test-points/references"
        ref.mkdir(parents=True)
        (ref / "design-audit.md").write_text("审查")
        (ref / "independent-review.md").write_text("审查协议")
        value = traceable_points()
        factory = FakeFactory(
            [
                json.dumps(analysis()),
                json.dumps(value),
                json.dumps({"issues": []}),
                json.dumps({"issues": []}),
                json.dumps({"cases": [{**case("【登录】验证登录"), "case_id": "MODEL-99"}]}),
            ]
        )
        stage_outputs: list[str] = []
        result = await run_functional_chain(
            source_text=json.dumps(material()),
            session_key="demo:functional",
            workspace=workspace,
            analysis_skill_name="mtx-analyze-functional-requirements",
            case_name_skill_name="mtx-generate-traceable-test-points",
            detailed_case_skill_name="mtx-generate-solution-test-cases",
            on_requirement_analysis_result=stage_outputs.append,
            on_case_names_result=stage_outputs.append,
            from_config=factory,
        )
        points_output = json.loads(result.case_names_output)
        self.assertEqual(points_output["reviewStatus"], "independent_reviewed")
        self.assertEqual(len(stage_outputs), 2)
        generated_cases = json.loads(result.detailed_cases_output)["cases"]
        self.assertEqual(UUID(generated_cases[0]["case_id"]).version, 4)
        sessions = [call["session_key"] for call in factory.bot.calls]
        self.assertEqual(len(sessions), 5)
        self.assertEqual(sessions[:2], ["demo:functional", "demo:functional"])
        self.assertEqual(len(set(sessions[2:-1])), 2)
        self.assertTrue(all(":audit-" in session for session in sessions[2:-1]))
        self.assertTrue(sessions[-1].startswith("demo:functional:module:"))
        self.assertIn("mtx-generate-traceable-test-points", factory.bot.calls[1]["message"])
        self.assertIn('"module": "登录"', factory.bot.calls[-1]["message"])

    async def test_each_stage_invokes_only_its_own_skill(self):
        from testing_agent_ai_worker.models.task import Task, TaskPayload
        from testing_agent_ai_worker.platform.skills import required_skills
        from testing_agent_ai_worker.tasks.api_case_generate.chain import run_api_stage
        from tests.unit.tasks.api_case_generate.test_api_stages import design_for

        extraction = (
            '{"read_one":{"path":"/api/read_one","method":"GET",'
            '"query":{"q":"string (必传) # 关键字"},"response":{"id":"string"}}}'
        )
        design = json.dumps(design_for(["read_one"]), ensure_ascii=False)
        yaml_text = (
            "cases:\n"
            "  - {name: read_one-正向-全参数, description: 验证完整参数查询成功, "
            "orderNo: 1, method: GET, urlTemplate: /api/read_one, query: {q: value}, "
            "bodyType: none, assertRules: ["
            "{name: a, orderNo: 1, assertSource: status_code, comparator: gte, expectedValue: '200'}, "
            "{name: b, orderNo: 2, assertSource: status_code, comparator: lt, expectedValue: '300'}, "
            "{name: c, orderNo: 3, assertSource: body_jsonpath, targetExpr: $.id, comparator: exists, expectedValue: ''}]}\n"
            "  - {name: read_one-反向-缺少查询参数, description: 验证缺少必填查询参数时请求被拒绝, "
            "orderNo: 2, method: GET, urlTemplate: /api/read_one, query: {}, "
            "bodyType: none, assertRules: ["
            "{name: a, orderNo: 1, assertSource: status_code, comparator: gte, expectedValue: '400'}, "
            "{name: b, orderNo: 2, assertSource: status_code, comparator: lt, expectedValue: '500'}]}\n"
        )
        payload = {
            "apiExtraction": json.loads(extraction),
            "requirement": {"requirementId": "r1"},
        }
        design_input = json.dumps(payload, ensure_ascii=False)
        payload["apiDesign"] = json.loads(design)
        for stage, name, source, result in [
            ("interface_extract", "mtx-extract-interface-test-config", "{}", extraction),
            ("api_design", "api-case-designer", design_input, design),
            (
                "generate",
                "mtx-generate-api-test-case",
                json.dumps(payload, ensure_ascii=False),
                yaml_text,
            ),
        ]:
            task = Task(
                task_id="t",
                task_type="api_case_generate",
                checkpoint_enabled=True,
                current_stage=stage,
                payload=TaskPayload(metadata={"apiWorkflowVersion": "api_three_stage/1.0"}),
            )
            self.assertEqual(required_skills(task), [name])
            factory = FakeFactory([result])
            output = await run_api_stage(
                stage=stage, input_text=source, session_key="run", from_config=factory
            )
            if stage == "generate":
                generated = yaml.safe_load(output)["cases"]
                self.assertEqual(
                    [case["name"] for case in generated],
                    ["read_one-正向-全参数", "read_one-反向-缺少查询参数"],
                )
                self.assertEqual([case["orderNo"] for case in generated], [1, 2])
            else:
                self.assertEqual(output, result)
            self.assertEqual(len(factory.bot.calls), 1)
            self.assertIn(name, factory.bot.calls[0]["message"])
