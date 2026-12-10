import json
import unittest

import yaml

from tests.support.agent import FakeFactory


class PiChainRunnerTests(unittest.IsolatedAsyncioTestCase):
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
