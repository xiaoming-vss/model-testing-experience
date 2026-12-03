"""Build the fixed context for one repository profile call."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.requirement_artifacts import requirement_content
from testing_agent_ai_worker.tasks.repository_profile.workspace import ProfileWorkspace


@dataclass(slots=True)
class ProfileContext:
    text: str
    manifest: dict[str, Any]


def build_profile_context(task: Task, workspace: ProfileWorkspace) -> ProfileContext:
    """Describe the selected material and the readable repository roots."""

    parts: list[str] = ["# 已审核材料整理"]
    if task.requirement_input is None or not task.requirement_input.document_content.strip():
        raise ValueError("任务快照缺少已审核材料整理")
    parts.append(requirement_content(task.requirement_input.document_content))

    parts.append("# 可分析仓库")
    parts.append(json.dumps(workspace.manifest["repositories"], ensure_ascii=False, indent=2))
    if workspace.unavailable:
        parts.append("# 无法读取的仓库")
        parts.append(json.dumps(workspace.manifest["unavailable"], ensure_ascii=False, indent=2))
    return ProfileContext(
        text="\n\n".join(part for part in parts if part), manifest=workspace.manifest
    )
