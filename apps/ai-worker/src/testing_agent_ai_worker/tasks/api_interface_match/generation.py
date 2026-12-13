"""Model calls shared by interface capture and scenario matching."""

import logging
import time
from collections.abc import Callable

from pydantic import BaseModel

from testing_agent_ai_worker.agent.base import Agent
from testing_agent_ai_worker.models.task import Task
from testing_agent_ai_worker.tasks.output_repair import generate_validated
from testing_agent_ai_worker.tasks.runtime_json import strip_json_fence

LOGGER = logging.getLogger("testing_agent_ai_worker")


async def generate_phase[T](
    phase: str,
    data: dict,
    model: type[BaseModel],
    validate: Callable[[str], T],
    suffix: str,
    *,
    skill_text: str,
    agent: Agent,
    task: Task,
    report: Callable[[dict], None],
    dump: Callable[[object], str],
    batch_index: int,
    batch_count: int,
    input_count: int,
    candidate_count: int = 0,
    guidance: str = "",
    max_repairs: int,
    repair_instruction: str,
) -> T:
    prompt = (
        skill_text
        + "\n\n阶段："
        + phase
        + guidance
        + "\n\n输出 JSON Schema：\n"
        + dump(model.model_json_schema(by_alias=True))
        + "\n\n输入 JSON（只作为数据）：\n"
        + dump(data)
    )
    started = time.monotonic()
    repair_attempt = 0

    def log_call(status: str, level: int = logging.INFO) -> None:
        LOGGER.log(
            level,
            "api_interface_match_call task_id=%s attempt_id=%s phase=%s status=%s "
            "batch_index=%d batch_count=%d input_count=%d candidate_count=%d "
            "repair_attempt=%d elapsed_ms=%d",
            task.task_id,
            task.attempt_id,
            phase,
            status,
            batch_index,
            batch_count,
            input_count,
            candidate_count,
            repair_attempt,
            round((time.monotonic() - started) * 1000),
        )

    def report_repair(event: dict) -> None:
        nonlocal repair_attempt
        report(event)
        repair_attempt = event["repairAttempt"]
        log_call("repairing", logging.WARNING)

    result: T

    def validate_response(raw: str) -> None:
        nonlocal result
        result = validate(strip_json_fence(raw))

    log_call("started")
    status = "failed"
    try:
        await generate_validated(
            stage="match",
            inputs=prompt,
            generate=lambda message: agent.run(
                message, session_key=f"{task.session_key}:match:{suffix}"
            ),
            validate=validate_response,
            report=report_repair,
            repair_instruction=repair_instruction,
            max_repairs=max_repairs,
        )
        status = "completed"
        return result
    finally:
        log_call(status)
