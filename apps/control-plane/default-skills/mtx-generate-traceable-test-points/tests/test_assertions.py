import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from review_checks import validate_issues
from validate import validate_artifacts


class AssertionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.material = {
            "schemaVersion": "0.2", "artifactType": "readable_requirement_material", "title": "任务",
            "sources": [{"id": "s", "name": "原文", "type": "document", "location": None}],
            "materialBlocks": [{"id": "b", "sourceId": "s", "parentId": None, "kind": "paragraph",
                                "locator": "正文", "content": {"text": "显示任务状态"}}],
            "questions": [], "functions": [],
        }
        self.scope = {
            "schemaVersion": "2.0", "artifactType": "test_scope_impact_risk",
            "testObjects": [], "impactAreas": [], "risks": [], "openQuestions": [
                {"id": "q", "question": "状态文案？", "sourceBlockIds": ["b"], "sourceQuestionIds": [],
                 "testObjectIds": [], "impactAreaIds": [], "riskIds": []}
            ], "nonTestableBlocks": [],
        }
        self.refs = dict(materialBlockIds=["b"], testObjectIds=[], impactAreaIds=[], riskIds=[],
                         materialQuestionIds=[], scopeQuestionIds=[])
        self.output = {
            "schemaVersion": "2.0", "artifactType": "traceable_test_points", "reviewStatus": "self_review_only",
            "testPoints": [
                dict(self.refs, id=f"tp-{i}", module="任务", dimension="功能场景", title="任务状态",
                     entry="列表", precondition="已有任务", basis="direct",
                     assertions=[{"id": f"tp-{i}.a1", "check": "显示状态", "materialBlockIds": ["b"]}])
                for i in range(1, 27)
            ],
        }

    def test_assertion_ownership(self) -> None:
        self.assertEqual([], validate_artifacts(self.material, self.scope, self.output))
        point = self.output["testPoints"][0]
        original = point["assertions"][0]
        for change in ({"id": "tp-2.a1"}, {"materialBlockIds": ["unknown"]},
                       {"needsReview": True, "exclusionReason": "范围外"}, {"reviewReason": "待确认"}):
            point["assertions"] = [dict(original, **change)]
            self.assertTrue(validate_artifacts(self.material, self.scope, self.output))
        point["assertions"] = [original, original]
        self.assertTrue(validate_artifacts(self.material, self.scope, self.output))

    def test_review_batch(self) -> None:
        issue = dict(self.refs, kind="unsupported", targetType="assertion", targetId="tp-1.a1",
                     issue="未确认", suggestion="暂缓")
        args = ([issue], self.material, self.scope, self.output)
        ids = [p["id"] for p in self.output["testPoints"]]
        self.assertEqual([], validate_issues(*args, "basis", ids[:25]))
        self.assertTrue(validate_issues(*args, "basis", ids[1:]))
        self.assertTrue(validate_issues(*args, "basis", ids))
        issue.update(kind="missing", targetType="missing", targetId=None)
        self.assertTrue(validate_issues(*args, "basis", ids[:1]))
        for phase in ("coverage", "global_coverage"):
            self.assertEqual([], validate_issues(*args, phase))
