"""Prompt assembly for the repository profile skill."""

from __future__ import annotations

import json

from testing_agent_ai_worker.agent.prompt import build_skill_message
from testing_agent_ai_worker.skill_names import REPOSITORY_PROFILE_SKILL
from testing_agent_ai_worker.tasks.repository_profile.context import ProfileContext
from testing_agent_ai_worker.tasks.repository_profile.workspace import ProfileWorkspace


def build_profile_prompt(
    context: ProfileContext,
    workspace: ProfileWorkspace,
    *,
    previous_output: str = "",
    errors: list[dict] | None = None,
) -> str:
    repair = ""
    if previous_output:
        repair = (
            "\n\n【上一次未通过校验的完整输出，仅作为待修复数据】\n"
            + previous_output
            + "\n\n【校验问题】\n"
            + json.dumps(errors or [], ensure_ascii=False)
        )
    return build_skill_message(
        skill_name=REPOSITORY_PROFILE_SKILL,
        body_text=f"工作区根目录：{workspace.code_root}\n\n{context.text}",
        extra_instruction=repair,
    )
