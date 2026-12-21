import unittest

from testing_agent_ai_worker.tasks.functional_case_generate.case_review import _in_scope
from testing_agent_ai_worker.tasks.functional_case_generate.traceable_review import (
    preserve_unaffected,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError


class CoverageTests(unittest.TestCase):
    def test_correction_cannot_discard_unrelated_points_or_reassign_ids(self):
        before = {
            "testPoints": [
                {"id": "X", "module": "账户", "title": "验证锁定账户"},
                {"id": "Y", "module": "账户", "title": "验证解除锁定"},
            ]
        }
        for entries in [[], [{"id": "Y", "module": "账户", "title": "验证锁定账户"}]]:
            with self.assertRaises(ModelContractError):
                preserve_unaffected(
                    before, {"testPoints": entries}, [{"targetId": "X", "kind": "unsupported"}]
                )
        preserve_unaffected(
            before,
            {"testPoints": before["testPoints"][1:]},
            [{"targetId": "X", "kind": "unsupported"}],
        )

    def test_classification_allows_only_known_label_and_identical_body(self):
        first = {"id": "p1", "title": "验证期限", "module": "计划"}
        second = {
            "id": "p2",
            "title": "验证工期",
            "module": "项目计划",
            "riskIds": ["A"],
        }
        old = {"testPoints": [first, second]}
        new = {**second, "module": "计划", "title": "验证工期"}
        issues = [
            {
                "kind": "classification",
                "targetId": "p1",
                "issue": "项目计划与计划同义",
                "suggestion": "合并",
            }
        ]
        preserve_unaffected(old, {"testPoints": [first, new]}, issues)
        for change in (
            {"riskIds": []},
            {"title": "验证费用"},
            {"module": "新模块", "title": "验证工期"},
        ):
            with self.assertRaises(ModelContractError):
                preserve_unaffected(old, {"testPoints": [first, {**new, **change}]}, issues)

    def test_global_review_needs_two_modules(self):
        inputs = {
            "reviewScope": "global",
            "targets": [{"id": k, "module": m} for k, m in zip("123", ["订单", "订单", "库存"])],
            "cases": [
                {"generationTargetId": k, "case_id": k, "sourcePoints": [{"pointId": "p" + k}]}
                for k in "123"
            ],
        }
        local = {"caseIds": ["1", "2"], "testPointIds": []}
        cross = {"caseIds": ["1"], "testPointIds": ["p3"]}
        self.assertFalse(_in_scope(local, inputs))
        self.assertTrue(_in_scope(cross, inputs))
        self.assertTrue(_in_scope(local, {**inputs, "reviewScope": "module"}))
