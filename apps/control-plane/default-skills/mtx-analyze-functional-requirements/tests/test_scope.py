import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import validate


class ScopeTests(unittest.TestCase):
    def test_material_partition(self) -> None:
        material = {
            "schemaVersion": "0.2", "artifactType": "readable_requirement_material", "title": "任务",
            "sources": [{"id": "s", "name": "原文", "type": "document", "location": None}],
            "materialBlocks": [
                {"id": key, "sourceId": "s", "parentId": None, "kind": "paragraph",
                 "locator": key, "content": {"text": text}}
                for key, text in [("b", "显示任务状态"), ("footer", "页码")]
            ],
            "functions": [], "questions": [],
        }
        obj = {"id": "o", "sourceBlockIds": ["b"], "basisStatus": "confirmed", "name": "任务",
               "type": "列表", "description": "任务状态", "exclusions": []}
        for ignored, entries, invalid in [
            (["footer"], ["列表"], False), ([], ["列表"], True), (["footer", "b"], ["列表"], True),
            (["footer", "unknown"], ["列表"], True), (["footer"], [], True),
        ]:
            scope = {
                "schemaVersion": "2.0", "artifactType": "test_scope_impact_risk",
                "testObjects": [dict(obj, entries=entries)], "impactAreas": [], "risks": [],
                "openQuestions": [],
                "nonTestableBlocks": [{"blockId": key, "reason": "页码"} for key in ignored],
            }
            with self.subTest(ignored=ignored, entries=entries):
                if invalid:
                    with self.assertRaises(ValueError):
                        validate.validate_artifacts(scope, material)
                else:
                    validate.validate_artifacts(scope, material)
