"""Resolve adopted instructions separately from generation. Never pass previous outputs."""

import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

from testing_agent_ai_worker.agent import create_agent
from testing_agent_ai_worker.agent.cancellation import run_task_async
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.skill_names import FEEDBACK_SKILL
from testing_agent_ai_worker.tasks.functional_case_generate.validation import (
    context,
    generate_validated,
)
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError


def _answers(text: str) -> list[str]:
    """Only accept verbatim answers, never examples embedded in Studio's question headings."""
    sections = re.split(r"(?m)^【[^】\n]+】", text)
    if len(sections) == 1:
        return [text]
    answers = []
    for section in sections[1:]:
        match = re.search(r"(?m)^(?:答复|补充)[:：](.*)", section, re.S | re.M)
        if match:
            answers.append(match[1].replace("[请填写已确认的信息]", "").strip())
    return answers or [text]


def validate_decisions(output: dict, records: dict) -> None:
    if output["items"].keys() != records.keys():
        raise ModelContractError("每条用户反馈必须且只能归类一次")
    for key, items in output["items"].items():
        answers = _answers(records[key]["text"])
        if any(
            not any(x["quote"] in answer for answer in answers)
            for x in items
            if x["kind"] != "ignore"
        ):
            raise ModelContractError("quote 必须逐字摘自对应用户输入")


async def resolve_feedback(
    records: dict, generate: Callable[[str, str], Awaitable[Any]], *, rules: str
) -> list[dict]:
    async def run(mode: str, **data: Any) -> str:
        payload = {"mode": mode, "records": records, **data}
        return await generate_validated(
            stage="feedback_decisions",
            inputs=rules + "\n\n" + json.dumps(payload, ensure_ascii=False),
            generate=lambda text: generate(text, mode),
            post_validate=lambda out: validate_decisions(out, records),
        )

    raw = await run("extract")
    if len(records) > 1:
        raw = await run("verify", draft=json.loads(raw))
    items = json.loads(raw)["items"]
    effective = []
    for key in records:
        for item in items[key]:
            if item["kind"] == "conflict":
                raise UserFacingError(
                    "已采用的用户答复存在无法消解的冲突，请在材料整理中明确适用条件。"
                )
            if item["kind"] in {"fact", "scope"}:
                effective.append(dict(item, origin=key))
    return effective


def feedback_digest(feedback: list) -> str:
    return hashlib.sha256(
        b"reviewed-v2:" + json.dumps(feedback, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:16]


def resolve_for_task(feedback: list, *, workspace, config_path, session_key: str) -> list[dict]:
    if not feedback:
        return []
    path = Path(workspace) / "skills" / FEEDBACK_SKILL / "SKILL.md"
    try:
        rules = path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError) as exc:
        raise UserFacingError(f"无法读取反馈技能 {FEEDBACK_SKILL}") from exc
    if not rules:
        raise UserFacingError(f"反馈技能为空 {FEEDBACK_SKILL}")
    records = {f"F{i}": {"stage": x["stage"], "text": x["text"]} for i, x in enumerate(feedback, 1)}

    async def run():
        # Keep the attempt journal but do not report a fictitious feedback stage.
        execution = context.get()
        token = context.set(replace(execution, report=lambda _: None) if execution else None)
        try:

            async def invoke(text: str, phase: str):
                async with create_agent(
                    config_path=config_path, workspace=str(workspace), tools=()
                ) as bot:
                    return await bot.run(text, session_key=f"{session_key}:feedback:{phase}")

            return await resolve_feedback(records, invoke, rules=rules)
        finally:
            context.reset(token)

    return run_task_async(run())


def functional_material(
    text: str, feedback: list, *, workspace, config_path, session_key: str
) -> str:
    """A direct downstream regeneration can predate the latest adopted correction."""
    if not feedback:
        return text
    material = json.loads(text)
    inherited = "confirmed-" + feedback_digest(feedback)
    if any(
        s.get("type") == "user_confirmation" and s.get("id") == inherited
        for s in material.get("sources", [])
    ):
        return text
    decisions = resolve_for_task(
        feedback, workspace=workspace, config_path=config_path, session_key=session_key
    )
    if not decisions:
        return text
    # Prompt-only context: keep the original material block namespace and frozen JSON intact.
    material["effectiveDecisions"] = decisions
    return json.dumps(material, ensure_ascii=False)
