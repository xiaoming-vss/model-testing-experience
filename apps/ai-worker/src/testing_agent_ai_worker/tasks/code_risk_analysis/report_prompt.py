"""Prompt assembly for the formal code-risk skill and bounded repair."""

from __future__ import annotations

import json

from testing_agent_ai_worker.agent.prompt import build_skill_message
from testing_agent_ai_worker.skill_names import CODE_RISK_SKILL
from testing_agent_ai_worker.tasks.code_risk_analysis.context import ContextPackage
from testing_agent_ai_worker.tasks.code_risk_analysis.workspace import CodeWorkspace


def build_report_prompt(
    context: ContextPackage,
    workspace: CodeWorkspace,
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
        skill_name=CODE_RISK_SKILL,
        body_text=f"工作区根目录：{workspace.code_root}\n\n{context.text}",
        extra_instruction=repair,
    )
