"""Shared read-only agent calls for repository profiles and code risk analysis."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

from testing_agent_ai_worker.agent.cancellation import run_task_async
from testing_agent_ai_worker.agent.prompt import build_skill_message
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.models.task import GitlabCredentials, Task
from testing_agent_ai_worker.platform.http_client import PlatformHttpClient
from testing_agent_ai_worker.platform.task_reads import read_gitlab_credentials
from testing_agent_ai_worker.platform.task_source import parse_gitlab_credentials

READ_ONLY_TOOLS = ("read", "grep", "find", "ls")


def repository_credentials(client: PlatformHttpClient) -> Callable[[Task], list[GitlabCredentials]]:
    def fetch(task: Task) -> list[GitlabCredentials]:
        if not task.gitlab_credentials_url:
            raise UserFacingError("快照缺少 gitlabCredentialsUrl")
        payload = read_gitlab_credentials(client, task.gitlab_credentials_url, task_id=task.task_id)
        return parse_gitlab_credentials(payload)

    return fetch


def repository_output(result: Any) -> str:
    resolved = run_task_async(result) if hasattr(result, "__await__") else result
    text = getattr(resolved, "content", resolved)
    if not isinstance(text, str):
        raise ValueError("仓库分析结果必须是文本")
    return text


def build_repository_prompt(
    *,
    skill_name: str,
    context: str,
    code_root: Path,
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
        skill_name=skill_name,
        body_text=f"工作区根目录：{code_root}\n\n{context}",
        extra_instruction=repair,
    )
