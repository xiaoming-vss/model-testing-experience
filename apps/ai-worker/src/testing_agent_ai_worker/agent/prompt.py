"""Shared prompt helpers for every execution backend."""

from testing_agent_ai_worker.skill_names import API_EXTRACT_SKILL, API_GENERATE_SKILL

API_EXTRACTOR_LEGACY_JSON_ONLY_INSTRUCTION = (
    f"请直接返回符合 {API_EXTRACT_SKILL} skill 要求的接口配置 JSON，"
    "不要返回测试用例、meta/config/testCases 结构，"
    "不要返回 Markdown 代码块、解释文字或其他说明。"
)
API_GENERATOR_LEGACY_YAML_ONLY_INSTRUCTION = (
    f"请直接返回符合 {API_GENERATE_SKILL} skill 要求的 YAML 内容，"
    "严格按接口配置提取产物生成，不增加提取产物之外的用例或断言，"
    "不要返回 JSON、meta/config/testCases 结构，"
    "不要返回 Markdown 代码块、解释文字或其他说明。"
)


def append_stage_instruction(extra_instruction: str, stage_instruction: str) -> str:
    """按 API 链路约定拼接平台附加约束和阶段输出约束。"""

    if extra_instruction.strip():
        return "\n\n".join([extra_instruction.strip(), stage_instruction])
    return stage_instruction


def build_skill_message(*, skill_name: str, body_text: str, extra_instruction: str) -> str:
    """按“显式 skill 名称 + 正文 + 附加约束”的约定拼 prompt。"""

    parts = [
        f"请先加载本地 skill：{skill_name}，并严格遵循该 SKILL.md 的全部规则。",
        body_text.strip(),
    ]
    if extra_instruction.strip():
        parts.append(extra_instruction.strip())
    return "\n\n".join(part for part in parts if part)
