"""Module workspace isolation and compact, ordered progress snapshots."""

import asyncio
import inspect
import logging
import shutil
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from testing_agent_ai_worker.tasks.retention import private_directory, temporary_workspace

from .validation import ValidationContext, context


def report_preparation(phase: str) -> None:
    execution = context.get()
    if not execution or not execution.checkpoint:
        return
    execution.progress_sequence += 1
    logging.getLogger("testing_agent_ai_worker").info(
        "functional_preparation task_id=%s run_id=%s phase=%s hits=%d",
        execution.task_id,
        execution.run_id,
        phase,
        execution.checkpoint.hits,
    )
    execution.report(
        {
            "stage": "detailed_cases",
            "casePreparation": {"phase": phase, "sequence": execution.progress_sequence},
        }
    )


@contextmanager
def module_dispatch(workspace: str | None, dispatch: str) -> Iterator[Path | None]:
    if workspace is None:
        yield None
        return
    root = Path(workspace).absolute()
    with temporary_workspace(root / "module-runs" / dispatch, root) as directory:
        yield directory


def prepare_module_workspace(
    dispatch: Path | None, index: int, *, copy_skills: bool = True
) -> str | None:
    """Copy skills so module agents cannot overwrite each other's working files."""
    if dispatch is None:
        return None
    skills = dispatch.parent.parent / "skills"
    target = private_directory(dispatch / str(index), dispatch)
    if copy_skills and skills.is_dir():
        shutil.copytree(skills, target / "skills", dirs_exist_ok=True)
    return str(target)


class ModuleProgress:
    """Serialize complete snapshots; never send prompts, credentials or partial cases."""

    def __init__(
        self,
        modules: list[str],
        execution: ValidationContext | None,
        *,
        stage: str = "detailed_cases",
    ) -> None:
        self.concurrency = (
            (execution.detailed_case_concurrency if execution else 4)
            if stage == "detailed_cases"
            else max(1, execution.point_draft_concurrency if execution else 4)
        )
        self.execution = execution
        self.stage = stage
        self.details: dict[str, Any] = {}
        self.sequence = execution.progress_sequence if execution else 0
        self.status = "running"
        self.started: dict[int, float] = {}
        self.lock = asyncio.Lock()
        self.modules: list[dict[str, Any]] = [
            {
                "id": str(i),
                "module": name[:512],
                "status": "queued",
                "elapsedMs": 0,
                "caseCount": 0,
                "repairAttempt": 0,
                **({"pointCount": 0} if stage == "case_names" else {}),
            }
            for i, name in enumerate(modules)
        ]

    async def emit(
        self, index: int | None = None, status: str | None = None, **fields: Any
    ) -> None:
        async with self.lock:
            if index is not None:
                if status == "running":
                    self.started.setdefault(index, time.monotonic())
                self.modules[index].update(fields)
                if status:
                    self.modules[index]["status"] = status
                if index in self.started:
                    self.modules[index]["elapsedMs"] = round(
                        (time.monotonic() - self.started[index]) * 1000
                    )
            else:
                if status:
                    self.status = status
                self.details.update(fields)
            self.sequence += 1
            if self.execution:
                self.execution.progress_sequence = self.sequence
            snapshot = {
                "sequence": self.sequence,
                "stage": self.stage,
                **self.details,
                "concurrency": self.concurrency,
                "status": self.status,
                "modules": [dict(module) for module in self.modules],
            }
            if self.execution:
                reported = await asyncio.to_thread(
                    self.execution.report, {"stage": self.stage, "moduleGeneration": snapshot}
                )
                if inspect.isawaitable(reported):
                    await reported

    async def stop(self, status: str) -> None:
        for index, module in enumerate(self.modules):
            if module["status"] in {"queued", "running", "repairing"}:
                module["status"] = "canceled"
                if index in self.started:
                    module["elapsedMs"] = round((time.monotonic() - self.started[index]) * 1000)
        await self.emit(status=status)
