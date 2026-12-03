import unittest

from testing_agent_ai_worker.agent.prompt import (
    append_stage_instruction,
    build_skill_message,
)


class PiPromptTests(unittest.TestCase):
    def test_append_stage_instruction_appends_to_extra_instruction_like_api_chain(self) -> None:
        self.assertEqual(
            append_stage_instruction(" 优先覆盖核心链路 ", "只返回 JSON"),
            "优先覆盖核心链路\n\n只返回 JSON",
        )

    def test_append_stage_instruction_returns_stage_instruction_when_extra_is_blank(self) -> None:
        self.assertEqual(append_stage_instruction("  ", "只返回 JSON"), "只返回 JSON")

    def test_build_skill_message_asks_pi_to_load_local_skill_first(self) -> None:
        self.assertEqual(
            build_skill_message(
                skill_name="mtx-analyze-functional-requirements",
                body_text="需求正文",
                extra_instruction="只返回 JSON",
            ),
            "\n\n".join(
                [
                    "请先加载本地 skill：mtx-analyze-functional-requirements，并严格遵循该 SKILL.md 的全部规则。",
                    "需求正文",
                    "只返回 JSON",
                ]
            ),
        )


if __name__ == "__main__":
    unittest.main()
