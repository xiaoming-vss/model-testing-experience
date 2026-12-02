import os
import unittest
from pathlib import Path

SKILL_ROOTS = [
    Path(
        os.environ.get(
            "DEFAULT_SKILL_SOURCE",
            Path(__file__).resolve().parents[3] / "control-plane" / "default-skills",
        )
    ),
]
TARGET_SKILLS = (
    "mtx-analyze-functional-requirements",
    "mtx-generate-traceable-test-points",
    "mtx-generate-solution-test-cases",
)


class RequirementAnswerHandoffSkillTests(unittest.TestCase):
    def test_requirement_skills_preserve_the_scope_of_confirmed_criteria(self):
        checked = 0
        for root in SKILL_ROOTS:
            for name in TARGET_SKILLS:
                path = root / name / "SKILL.md"
                if not path.is_file():
                    continue
                content = path.read_text(encoding="utf-8")
                if name == "mtx-analyze-functional-requirements":
                    prompt = (root / name / "prompts/scope-analysis.md").read_text(encoding="utf-8")
                    self.assertIn("prompts/scope-analysis.md", content)
                    self.assertIn("先将答复补充到材料整理并审核", prompt)
                    self.assertIn("本期范围决定写在对应测试对象的 `description`", prompt)
                    checked += 1
                    continue
                if name == "mtx-generate-traceable-test-points":
                    self.assertIn("对应测试点的 `confirmedCriteria`", content)
                    self.assertIn("需求本身的变更按材料整理流程确认", content)
                    self.assertIn("`coverageGaps: []`", content)
                    input_fields = (root / name / "references/input-fields.md").read_text(
                        encoding="utf-8"
                    )
                    self.assertIn("`testObjects[].description` 中的本期范围决定", input_fields)
                    checked += 1
                    continue
                self.assertIn("同次冻结测试点的 `confirmedCriteria`", content)
                self.assertIn("需求本身的变更通过材料整理流程确认", content)
                material_prompt = (
                    root
                    / "mtx-organize-requirement-material"
                    / "prompts"
                    / "material-organizing.md"
                ).read_text(encoding="utf-8")
                self.assertIn("删除已解决", material_prompt)
                self.assertIn("部分答复只保留", material_prompt)
                self.assertIn("写明本期排除的具体范围（含单项细节）", material_prompt)
                checked += 1
        self.assertGreaterEqual(checked, len(TARGET_SKILLS))


if __name__ == "__main__":
    unittest.main()
