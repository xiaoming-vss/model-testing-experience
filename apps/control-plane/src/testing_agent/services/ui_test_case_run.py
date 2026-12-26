from __future__ import annotations

from typing import Any

from sqlalchemy import select

from testing_agent.core.enums import RunStatus
from testing_agent.core.errors import (
    ErrApiEnvironmentKindMismatch,
    ErrBadRequest,
    ErrForbidden,
    ErrNotFound,
    ErrUiCaseInvalidated,
    ErrUiRunEnvironmentMismatch,
    ErrUiRunVariableMissing,
    dynamic_error,
)
from testing_agent.core.sid import new_id
from testing_agent.domain.ui_missing_fields import require_complete_ui_steps
from testing_agent.domain.ui_variable_check import missing_variables
from testing_agent.models.api_environment import ApiEnvironment
from testing_agent.models.api_environment_var import ApiEnvironmentVar
from testing_agent.models.project import Project
from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint import Sprint
from testing_agent.models.ui_test_case import UiTestCase
from testing_agent.models.ui_test_case_run import UiTestCaseRun
from testing_agent.models.ui_test_suite import UiTestSuite
from testing_agent.models.ui_test_suite_run import UiTestSuiteRun, UiTestSuiteRunItem
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.run_archive import hydrate
from testing_agent.repositories.ui_test_case_run import UiTestCaseRunRepository
from testing_agent.schemas.ui_run import (
    DebugRunUiCaseRequest,
    RunUiSuiteRequest,
    UiCaseRunResponse,
    UiSuiteRunResponse,
)
from testing_agent.services.common import dump, paged_payload
from testing_agent.services.project_access import (
    ProjectAction,
    require_project_id,
    resolve_suite_requirement,
)
from testing_agent.services.ui_execution_payload import (
    ui_case_payload,
    ui_environment_payload,
    ui_suite_payload,
)


class UiCaseRunContext:
    def __init__(
        self,
        case: UiTestCase,
        suite: UiTestSuite | None,
        requirement: Requirement | None,
        sprint: Sprint | None,
        project: Project,
    ):
        self.case = case
        self.suite = suite
        self.requirement = requirement
        self.sprint = sprint
        self.project = project


class UiSuiteRunContext:
    def __init__(self, suite: UiTestSuite, project: Project) -> None:
        self.suite = suite
        self.project = project


def dump_case_run(run: UiTestCaseRun) -> dict:
    data = dump(UiCaseRunResponse, run)
    data["success"] = run.status in {"success", "passed", "completed"}
    if files := snapshot_test_data_files(run.snapshot_json):
        data["testDataFiles"] = files
    return data


def dump_suite_run(run: UiTestSuiteRun) -> dict:
    data = dump(UiSuiteRunResponse, run)
    data["success"] = run.status in {"success", "passed", "completed"}
    return data


def suite_run_item_case_name(item: UiTestSuiteRunItem) -> str:
    snapshot = item.snapshot_json
    if not isinstance(snapshot, dict):
        return ""
    case_snapshot = snapshot.get("case")
    if not isinstance(case_snapshot, dict):
        return ""
    return str(case_snapshot.get("name") or "")


def snapshot_test_data_files(snapshot: Any) -> list[dict[str, Any]]:
    case = snapshot.get("case") if isinstance(snapshot, dict) else None
    steps = case.get("stepsJson") if isinstance(case, dict) else None
    if not isinstance(steps, list):
        return []
    files = []
    for step_number, step in enumerate(steps, 1):
        if (
            not isinstance(step, dict)
            or step.get("enabled") is False
            or step.get("keyword") != "upload_file"
        ):
            continue
        file = step.get("testDataFile")
        if not isinstance(file, dict):
            continue
        version, filename = file.get("testDataVersion"), file.get("filename")
        if type(version) is int and version > 0 and isinstance(filename, str) and filename:
            files.append({"stepNumber": step_number, "version": version, "filename": filename})
    return files


class UiTestCaseRunService:
    def __init__(self, repository: UiTestCaseRunRepository):
        self.repository = repository

    async def _resolve_sprint(
        self,
        context: UiCaseRunContext | UiSuiteRunContext,
        requested_sprint_id: str | None,
    ) -> Sprint | None:
        if requested_sprint_id is None:
            return context.sprint if isinstance(context, UiCaseRunContext) else None
        sprint = await self.repository.get_sprint(requested_sprint_id)
        if sprint is None or sprint.project_id != context.project.project_id:
            raise dynamic_error(ErrBadRequest, "迭代不属于当前项目")
        return sprint

    async def get_accessible_suite(
        self,
        user_id: str,
        suite_id: str,
        *,
        action: ProjectAction = "read",
    ) -> UiSuiteRunContext:
        suite = await self.repository.get_suite(suite_id)
        if suite is None:
            raise ErrNotFound()
        project = await require_project_id(
            self.repository.session, user_id, suite.project_id, action=action
        )
        return UiSuiteRunContext(suite, project)

    async def get_accessible_case(
        self,
        user_id: str,
        case_id: str,
        *,
        suite_id: str | None = None,
        action: ProjectAction = "read",
    ) -> UiCaseRunContext:
        case = await self.repository.get_case(case_id)
        if case is None:
            raise ErrNotFound()
        project = await require_project_id(
            self.repository.session, user_id, case.project_id, action
        )
        suite = None
        if suite_id is not None:
            suite = await self.repository.get_suite(suite_id)
            if (
                suite is None
                or suite.project_id != case.project_id
                or not await self.repository.has_item(suite_id, case_id)
            ):
                raise ErrNotFound()
        requirement, sprint = await resolve_suite_requirement(
            self.repository, case.requirement_id, case.project_id
        )
        return UiCaseRunContext(case, suite, requirement, sprint, project)

    async def _selected_environment(self, environment_id: str, project_id: str) -> ApiEnvironment:
        environment = await self.repository.session.scalar(
            select(ApiEnvironment).where(ApiEnvironment.environment_id == environment_id)
        )
        if environment is None:
            raise ErrNotFound()
        if environment.project_id != project_id:
            raise ErrUiRunEnvironmentMismatch()
        if environment.kind != "ui":
            raise ErrApiEnvironmentKindMismatch()
        return environment

    async def _ensure_variables_available(
        self, environment: ApiEnvironment, cases: list[Any]
    ) -> None:
        names = (
            await self.repository.session.scalars(
                select(ApiEnvironmentVar.var_key).where(
                    ApiEnvironmentVar.environment_id == environment.environment_id
                )
            )
        ).all()
        payload = [
            {"caseId": case.case_id, "name": case.name, "stepsJson": case.steps_json or []}
            for case in cases
        ]
        try:
            missing = missing_variables(
                payload,
                {str(name) for name in names},
                base_url=environment.base_url,
            )
        except ValueError as exc:
            raise dynamic_error(ErrBadRequest, f"用例变量引用不合法：{exc}") from exc
        if missing:
            raise dynamic_error(
                ErrUiRunVariableMissing,
                f"运行前校验未通过：{len(missing)} 处变量无法解析",
                {"missingVariables": missing},
            )

    async def debug_run_case(
        self,
        user_id: str,
        case_id: str,
        body: DebugRunUiCaseRequest,
        *,
        run_id: str | None = None,
        live_debug: bool = False,
    ) -> dict:
        context = await self.get_accessible_case(
            user_id, case_id, suite_id=body.suite_id, action="execute"
        )
        if context.case.invalidated_at is not None:
            raise ErrUiCaseInvalidated()
        require_complete_ui_steps(context.case.steps_json)
        environment = await self._selected_environment(
            body.environment_id, context.project.project_id
        )
        await self._ensure_variables_available(environment, [context.case])
        sprint = await self._resolve_sprint(context, body.sprint_id)
        run_id = run_id or new_id()
        run = UiTestCaseRun(
            run_id=run_id,
            case_id=context.case.case_id,
            suite_id=body.suite_id,
            project_id=context.project.project_id,
            requirement_id=(
                context.requirement.requirement_id if context.requirement is not None else None
            ),
            requirement_name=(context.requirement.name if context.requirement is not None else ""),
            sprint_id=sprint.sprint_id if sprint is not None else None,
            sprint_name=sprint.name if sprint is not None else "",
            environment_id=environment.environment_id,
            environment_name=environment.name,
            trigger_user_id=user_id,
            trigger_type="live_debug" if live_debug or body.live_debug else "manual",
            status=RunStatus.PENDING.value,
            snapshot_json={
                "runId": run_id,
                "suite": {
                    **ui_suite_payload(context.suite),
                    **body.model_dump(
                        by_alias=True,
                        exclude_none=True,
                        include={
                            "headless",
                            "slow_mo_ms",
                            "viewport_width",
                            "viewport_height",
                            "default_step_timeout_ms",
                        },
                    ),
                },
                "case": ui_case_payload(context.case, body.suite_id),
                "environment": ui_environment_payload(environment),
            },
            step_results_json=[],
        )
        task = WorkerTask(
            project_id=run.project_id,
            domain="ui",
            task_id=new_id(),
            task_type="case_debug",
            run_id=run.run_id,
            status=RunStatus.PENDING.value,
        )
        self.repository.add_all([run, task])
        await self.repository.commit()
        initial = dump_case_run(run)
        from testing_agent.services.test_run_notifications import notify_task_available

        await notify_task_available()
        return initial

    async def get_case_run(self, user_id: str, run_id: str) -> dict:
        run = await self.repository.get_case_run(run_id)
        if run is None or run.trigger_type == "ai_draft_replay":
            raise ErrNotFound()
        await require_project_id(self.repository.session, user_id, run.project_id, action="read")
        if run.trigger_type == "live_debug" and run.trigger_user_id != user_id:
            raise ErrForbidden()
        await hydrate(self.repository.session, [run])
        return dump_case_run(run)

    async def run_suite(self, user_id: str, suite_id: str, body: RunUiSuiteRequest) -> dict:
        context = await self.get_accessible_suite(user_id, suite_id, action="execute")
        all_cases = await self.repository.list_cases(suite_id)
        active = [
            (case, ref.order_no)
            for case, ref in all_cases
            if ref.enabled and case.invalidated_at is None
        ]
        cases = [case for case, _ in active]
        if all_cases and not cases:
            raise dynamic_error(ErrBadRequest, "UI 测试集没有可执行有效用例")
        for case in cases:
            require_complete_ui_steps(case.steps_json)
        environment = await self._selected_environment(
            body.environment_id, context.project.project_id
        )
        await self._ensure_variables_available(environment, cases)
        sprint = await self._resolve_sprint(context, body.sprint_id)
        suite_run_id = new_id()
        items = []
        for case, order in active:
            item_id = new_id()
            item = UiTestSuiteRunItem(
                item_id=item_id,
                suite_run_id=suite_run_id,
                case_id=case.case_id,
                order_no=order,
                continue_on_failure=False,
                status=RunStatus.PENDING.value,
                snapshot_json={
                    "itemId": item_id,
                    "caseId": case.case_id,
                    "case": ui_case_payload(case, suite_id, order),
                    "orderNo": order,
                    "continueOnFailure": False,
                    "status": "pending",
                },
            )
            items.append(item)
        run = UiTestSuiteRun(
            suite_run_id=suite_run_id,
            requirement_name="",
            suite_id=suite_id,
            project_id=context.project.project_id,
            sprint_id=sprint.sprint_id if sprint is not None else None,
            sprint_name=sprint.name if sprint is not None else "",
            environment_id=environment.environment_id,
            environment_name=environment.name,
            trigger_user_id=user_id,
            trigger_type="manual",
            status=RunStatus.PENDING.value,
            total_count=len(cases),
            snapshot_json={
                "suiteRunId": suite_run_id,
                "suite": ui_suite_payload(context.suite),
                "environment": ui_environment_payload(environment),
            },
        )
        task = WorkerTask(
            project_id=run.project_id,
            domain="ui",
            task_id=new_id(),
            task_type="suite_run",
            run_id=run.suite_run_id,
            status=RunStatus.PENDING.value,
        )
        self.repository.add_all([run, task])
        await self.repository.flush()
        for item in items:
            self.repository.add(item)
        await self.repository.commit()
        from testing_agent.services.test_run_notifications import notify_task_available

        await notify_task_available()
        await self.repository.refresh(run)
        return dump_suite_run(run)

    async def list_suite_runs(
        self, user_id: str, suite_id: str, page: int = 1, page_size: int = 20
    ) -> dict[str, Any]:
        if page < 1 or not 1 <= page_size <= 100:
            raise ErrBadRequest()
        await self.get_accessible_suite(user_id, suite_id, action="read")
        rows, total = await self.repository.page_suite_runs(suite_id, page, page_size)
        return paged_payload([dump_suite_run(row) for row in rows], total)

    async def get_suite_run(self, user_id: str, suite_run_id: str) -> dict:
        run = await self.repository.get_suite_run(suite_run_id)
        if run is None:
            raise ErrNotFound()
        await require_project_id(self.repository.session, user_id, run.project_id, action="read")
        return dump_suite_run(run)

    async def suite_report(self, user_id: str, suite_run_id: str) -> dict:
        run = await self.repository.get_suite_run(suite_run_id)
        if run is None:
            raise ErrNotFound()
        await require_project_id(self.repository.session, user_id, run.project_id, action="read")
        items = await self.repository.list_suite_items(suite_run_id)
        await hydrate(self.repository.session, items)
        data = dump_suite_run(run)
        data["items"] = [
            {
                "itemId": item.item_id,
                "caseId": item.case_id,
                "caseName": suite_run_item_case_name(item),
                "status": item.status,
                "orderNo": item.order_no,
                "stepResults": item.step_results_json or [],
                "errorMessage": item.error_message,
                "durationMs": item.duration_ms,
                "startedAt": item.started_at,
                "finishedAt": item.finished_at,
                **(
                    {"testDataFiles": files}
                    if (files := snapshot_test_data_files(item.snapshot_json))
                    else {}
                ),
            }
            for item in items
        ]
        return data
