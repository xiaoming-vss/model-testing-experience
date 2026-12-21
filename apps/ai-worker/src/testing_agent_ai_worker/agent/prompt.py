"""Shared prompt helpers for every execution backend."""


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


def distinct_instruction(extra_instruction: str, revision: str | None) -> str:
    """Historical snapshots can supply the revision through both channels."""
    return "" if revision and extra_instruction.strip() == revision.strip() else extra_instruction
