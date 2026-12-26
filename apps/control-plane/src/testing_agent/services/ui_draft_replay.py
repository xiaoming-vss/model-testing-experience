"""Execute a draft with the existing UI worker under the leased AI attempt."""

# transaction-bound: authorize the active lease and queue the draft in one transaction.
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import (
    ErrBadRequest,
    ErrForbidden,
    ErrNotFound,
    ErrUiRunVariableMissing,
    dynamic_error,
)
from testing_agent.core.sid import new_id
from testing_agent.domain.ui_missing_fields import require_complete_ui_steps
from testing_agent.domain.ui_variable_check import missing_variables
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.api_environment import ApiEnvironment
from testing_agent.models.api_environment_var import ApiEnvironmentVar
from testing_agent.models.ui_test_case_run import UiTestCaseRun
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.run_archive import hydrate
from testing_agent.schemas.ui_draft_replay import UiDraftReplayRequest
from testing_agent.services.environment_access import authorized_environment_vars
from testing_agent.services.execution_secrets import private_payload, protect_run, redact
from testing_agent.services.stage_storage.authorization import DirectWorkerAuthority
from testing_agent.services.test_run_notifications import notify_task_available
from testing_agent.services.ui_execution_payload import ui_environment_payload, ui_suite_payload
from testing_agent.services.ui_test_case import validate_ui_import_step
from testing_agent.services.worker_domains.read_access import ensure_read_lease


async def _environment(
    session: AsyncSession, project_id: str, actor_id: str, env_id: str
) -> tuple[ApiEnvironment, list[ApiEnvironmentVar]]:
    env = await session.scalar(
        select(ApiEnvironment).where(
            ApiEnvironment.environment_id == env_id,
            ApiEnvironment.project_id == project_id,
            ApiEnvironment.kind == "ui",
        )
    )
    if not env:
        raise ErrBadRequest()
    return env, await authorized_environment_vars(session, actor_id, env_id)


async def recorded_environment(
    session: AsyncSession, project_id: str, actor_id: str, env_id: str
) -> dict[str, Any]:
    env, rows = await _environment(session, project_id, actor_id, env_id)
    return {
        "environmentId": env.environment_id,
        "environmentName": env.name,
        "baseUrl": env.base_url,
        "variables": [
            {"name": r.var_key, "description": r.description, "isSecret": r.is_secret} for r in rows
        ],
    }


class UiDraftReplay:
    def __init__(self, session: AsyncSession, task: WorkerTask, authority: DirectWorkerAuthority):
        self.session = session
        self.task = task
        self.authority = authority
        self.source = authority.input_snapshot.get("source") or {}

    async def authorize(self) -> None:
        stage = await self.session.get(AiGenerationStage, self.authority.stage_id)
        if (
            self.task.task_type != "ui_case_generate"
            or not stage
            or stage.stage != "ui_yaml"
            or self.source.get("uiWorkflowVersion") != "ui_recorded/1.0"
        ):
            raise ErrNotFound()
        ensure_read_lease(self.task)

    async def environment(self) -> tuple[ApiEnvironment, list[ApiEnvironmentVar]]:
        env, rows = await _environment(
            self.session,
            self.authority.task.project_id,
            self.authority.actor_id,
            self.source["environmentId"],
        )
        if env.base_url != self.source["baseUrl"]:
            raise ErrBadRequest()
        return env, rows

    async def resolve(self, names: list[str]) -> dict[str, Any]:
        env, rows = await self.environment()
        requested = list(dict.fromkeys(names))
        values = {r.var_key: r.value for r in rows if r.var_key in requested}
        if "baseUrl" in requested:
            values["baseUrl"] = env.base_url
        ensure_read_lease(self.task)
        return {
            "values": values,
            "missing": [n for n in requested if n not in values],
            "secretNames": [r.var_key for r in rows if r.var_key in requested and r.is_secret],
        }

    async def create(self, body: UiDraftReplayRequest) -> dict[str, str]:
        if body.attempt_id != self.authority.attempt_id:
            raise ErrForbidden()
        allowed = self.source.get("retryCaseIds") or [
            c["caseId"] for c in self.source["functionalCases"]
        ]
        if body.function_case_id not in allowed:
            raise ErrBadRequest()
        steps = [validate_ui_import_step(step, 0, i) for i, step in enumerate(body.steps_json)]
        require_complete_ui_steps(steps)
        env, rows = await self.environment()
        case = {
            "caseId": None,
            "suiteId": None,
            "name": body.case_name,
            "enabled": True,
            "orderNo": 0,
            "stepsJson": steps,
        }
        try:
            missing = missing_variables([case], {r.var_key for r in rows}, base_url=env.base_url)
        except ValueError as exc:
            raise ErrBadRequest() from exc
        if missing:
            raise dynamic_error(
                ErrUiRunVariableMissing, "草稿变量无法解析", {"missingVariables": missing}
            )
        run_id = new_id()
        task_id = new_id()
        snapshot = {
            "runId": run_id,
            "aiAttemptId": body.attempt_id,
            "functionCaseId": body.function_case_id,
            "timeoutMs": body.timeout_ms,
            "writeMode": self.source["writeMode"],
            "triggerType": "ai_draft_replay",
            "suite": {**ui_suite_payload(None), "defaultStepTimeoutMs": 15000},
            "case": case,
            "environment": ui_environment_payload(env),
        }
        run = UiTestCaseRun(
            run_id=run_id,
            case_id=None,
            trigger_type="ai_draft_replay",
            trigger_user_id=self.authority.actor_id,
            project_id=env.project_id,
            requirement_id=self.authority.task.requirement_id,
            sprint_id=self.authority.task.sprint_id,
            environment_id=env.environment_id,
            environment_name=env.name,
            status="pending",
            snapshot_json=snapshot,
            step_results_json=[],
        )
        # Scrub diagnostics even when a failed step omitted usedVariables.
        protect_run(run, [row.value for row in rows if row.is_secret and row.value])
        worker = WorkerTask(
            project_id=env.project_id,
            domain="ui",
            task_id=task_id,
            task_type="case_debug",
            run_id=run_id,
            status="pending",
        )
        ensure_read_lease(self.task)
        self.session.add_all([run, worker])
        await self.session.commit()
        await notify_task_available()
        return {"runId": run_id, "workerTaskId": task_id, "status": "pending"}

    async def result(self, run_id: str) -> dict[str, Any]:
        run = await self.session.scalar(
            select(UiTestCaseRun).where(
                UiTestCaseRun.run_id == run_id,
                UiTestCaseRun.trigger_type == "ai_draft_replay",
                UiTestCaseRun.project_id == self.authority.task.project_id,
            )
        )
        if not run or (run.snapshot_json or {}).get("aiAttemptId") != self.authority.attempt_id:
            raise ErrNotFound()
        await hydrate(self.session, [run])
        secrets = private_payload(run).get("secrets", [])
        ensure_read_lease(self.task)
        return {
            "runId": run_id,
            "status": run.status,
            "durationMs": run.duration_ms,
            "errorMessage": redact(run.error_message, secrets),
            "tracePath": run.trace_path,
            "stepResults": redact(run.step_results_json or [], secrets),
            "usedVariables": redact(run.used_variables_json or [], secrets),
        }
