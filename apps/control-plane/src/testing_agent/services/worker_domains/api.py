from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.enums import RUN_TERMINAL_STATUSES, RunStatus
from testing_agent.core.errors import (
    AppError,
    ErrBadRequest,
    ErrForbidden,
    ErrNotFound,
    ErrWorkerLeaseLost,
)
from testing_agent.core.sid import new_id
from testing_agent.domain.api_dependency_graph import CAPABILITY as API_SCENARIO_CAPABILITY
from testing_agent.domain.worker_context import ApiWorkerContext
from testing_agent.models.api_case import ApiCase
from testing_agent.models.api_case_run import ApiCaseRun
from testing_agent.models.api_collection_run import ApiCollectionRun, ApiCollectionRunItem
from testing_agent.models.api_environment import ApiEnvironment
from testing_agent.models.api_environment_var import ApiEnvironmentVar
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.api_collection_run import ApiCollectionRunRepository
from testing_agent.repositories.api_environment import ApiEnvironmentRepository
from testing_agent.repositories.api_execution_rules import api_execution_rules
from testing_agent.repositories.suite_run_items import reconcile_item_counts
from testing_agent.repositories.worker_task import WorkerTaskRepository
from testing_agent.schemas.workers import (
    WorkerTaskEventRequest,
)
from testing_agent.services.api_request_render import (
    api_case_request_template,
    render_api_case_request,
)
from testing_agent.services.environment_access import authorized_environment_vars
from testing_agent.services.execution_secrets import private_payload, protect_run, redact
from testing_agent.services.worker_domains.events import (
    ITEM_RESULT_STATUSES,
    add_item_result_count,
    can_complete_suite_item,
    ensure_final_status,
    final_run_status,
    json_text,
    parse_event_time,
    start_suite_item,
)

logger = logging.getLogger(__name__)

UPGRADE_RERUN_REASON = "API 集合运行升级交接时缺少已冻结的请求快照，请重新发起运行"


class CollectionInputUnavailable(AppError):
    def __init__(
        self, message: str = "API 集合运行缺少可用的请求或文件快照，请重新发起运行"
    ) -> None:
        super().__init__(
            ErrWorkerLeaseLost.code,
            message,
            ErrWorkerLeaseLost.http_code,
        )


def extracted_environment_values(
    extract_results: list[dict[str, Any]] | None,
) -> dict[str, str]:
    values: dict[str, str] = {}
    for result in extract_results or []:
        if not result.get("success"):
            continue
        var_key = str(result.get("varKey") or "").strip()
        if not var_key:
            continue
        values[var_key] = str(result.get("value") or "")
    return values


async def save_extracted_environment_vars(
    session: AsyncSession,
    environment_id: str,
    extract_results: list[dict[str, Any]] | None,
    *,
    actor: str,
) -> list[str]:
    secrets: list[str] = []
    if not environment_id:
        return secrets
    for var_key, value in extracted_environment_values(extract_results).items():
        env_var = await session.scalar(
            select(ApiEnvironmentVar).where(
                ApiEnvironmentVar.environment_id == environment_id,
                ApiEnvironmentVar.var_key == var_key,
            )
        )
        if env_var:
            if env_var.is_secret:
                if env_var.secret_user_id != actor:
                    raise ErrForbidden()
                secrets.append(value)
            env_var.value = value
        else:
            session.add(
                ApiEnvironmentVar(
                    env_var_id=new_id(),
                    environment_id=environment_id,
                    var_key=var_key,
                    value=value,
                    is_secret=True,
                    secret_user_id=actor,
                    description="",
                )
            )

            secrets.append(value)
    return secrets


async def api_case_worker_snapshot(
    session: AsyncSession,
    task: WorkerTask,
    run: ApiCaseRun | None,
    context: ApiWorkerContext,
) -> dict[str, Any]:
    private = private_payload(run) if run else {}
    request_template = private.get("request_template")
    case_id = run.case_id if run else context.case_id
    collection_id = run.collection_id if run else context.collection_id
    environment_id = run.environment_id if run else ""
    request_snapshot = (
        (private.get("request_snapshot_json") or run.request_snapshot_json) if run else {}
    )
    runtime_vars = (private.get("runtime_vars_json") or run.runtime_vars_json) if run else {}

    if not request_snapshot and request_template is None and environment_id:
        api_case = await session.scalar(select(ApiCase).where(ApiCase.case_id == case_id))
        environment = await session.scalar(
            select(ApiEnvironment).where(ApiEnvironment.environment_id == environment_id)
        )
        if api_case and environment:
            env_vars = (
                await session.scalars(
                    select(ApiEnvironmentVar)
                    .where(ApiEnvironmentVar.environment_id == environment_id)
                    .order_by(ApiEnvironmentVar.created_at.asc())
                )
            ).all()
            rendered = render_api_case_request(api_case, environment, list(env_vars))
            request_snapshot = rendered.snapshot
            runtime_vars = rendered.runtime_vars

    api_case = (
        await session.scalar(select(ApiCase).where(ApiCase.case_id == case_id))
        if request_template is None
        else None
    )
    environment = (
        await session.scalar(
            select(ApiEnvironment).where(ApiEnvironment.environment_id == environment_id)
        )
        if environment_id and request_template is None
        else None
    )

    rules = (
        (await api_execution_rules(session, [case_id]))[case_id]
        if case_id is not None
        else {"extractRules": [], "assertRules": []}
    )

    payload = {
        "taskId": task.task_id,
        "runId": run.run_id if run else task.run_id,
        "collectionId": collection_id,
        "caseId": case_id,
        "environmentId": environment_id,
        "request": request_snapshot or {},
        "runtimeVarsJson": json_text(runtime_vars or {}),
        **rules,
    }
    if request_template is not None:
        payload["requestTemplate"] = request_template
    elif (
        api_case
        and environment
        and hasattr(api_case, "url_template")
        and hasattr(environment, "base_url")
    ):
        payload["requestTemplate"] = api_case_request_template(api_case, environment)
    if request_snapshot and (frozen_files := request_snapshot.get("files")) is not None:
        for key in ("request", "requestTemplate"):
            request = payload.get(key)
            if isinstance(request, dict):
                payload[key] = {**request, "bodyType": "multipart", "files": frozen_files}
    return payload


async def _collection_requests(
    repository: ApiCollectionRunRepository,
    task: WorkerTask,
    run: ApiCollectionRun,
    items: list[ApiCollectionRunItem],
    *,
    freeze_legacy: bool = False,
) -> tuple[dict[str, Any], Any]:
    try:
        private = private_payload(run)
    except AppError as exc:
        if exc.code != ErrForbidden.code:
            raise
        raise CollectionInputUnavailable() from None
    if not isinstance(private, dict):
        raise CollectionInputUnavailable()
    requests = private.get("collection_requests", {})
    if not isinstance(requests, dict):
        raise CollectionInputUnavailable()
    missing = [item for item in items if not requests.get(item.item_id)]
    scenario = task.required_capability == API_SCENARIO_CAPABILITY
    if scenario and not items:
        raise CollectionInputUnavailable()

    if missing:
        # Only an initial START can freeze inputs. An existing execution's
        # missing snapshot marks the upgrade boundary regardless of live inputs.
        if task.status in {RunStatus.RUNNING.value, RunStatus.STOPPING.value}:
            raise CollectionInputUnavailable(UPGRADE_RERUN_REASON)
        if scenario:
            raise CollectionInputUnavailable()
        if not freeze_legacy or task.status != RunStatus.CLAIMED.value:
            raise CollectionInputUnavailable("API 集合运行尚未冻结请求快照，请先开始任务")
        session = repository.session
        environment = await ApiEnvironmentRepository(session).get_environment(run.environment_id)
        if (
            environment is None
            or environment.project_id != run.project_id
            or environment.kind != "api"
        ):
            raise CollectionInputUnavailable()
        env_vars = await authorized_environment_vars(
            session, run.trigger_user_id, run.environment_id
        )
        secrets = {row.value for row in env_vars if row.is_secret and row.value}
        case_ids = list({item.case_id for item in missing})
        cases = await repository.legacy_snapshot_cases(
            run.collection_id, case_ids, include_request=True
        )
        rules = await api_execution_rules(session, case_ids)
        requests = dict(requests)
        for item in missing:
            case = cases.get(item.case_id)
            if case is None:
                raise CollectionInputUnavailable()
            try:
                rendered = render_api_case_request(case, environment, env_vars)
                template = api_case_request_template(case, environment)
            except (ValueError, TypeError, OverflowError):
                raise CollectionInputUnavailable() from None
            requests[item.item_id] = {
                "template": template,
                "request": rendered.snapshot,
                "runtime_vars": rendered.runtime_vars,
                "case_name": case.name,
                "enabled": case.enabled,
                "rules": rules[case.case_id],
            }

    for item in items:
        frozen = requests[item.item_id]
        if not isinstance(frozen, dict) or (scenario and not frozen.get("scenario")):
            raise CollectionInputUnavailable()
        for key in ("template", "request"):
            request = frozen.get(key)
            if not isinstance(request, dict) or (
                (request.get("files") or []) != (item.files_snapshot or [])
            ):
                raise CollectionInputUnavailable()

    if missing:
        # Save the reconstructed inputs and the exact values to redact in the
        # same transaction, before the Worker is allowed to fetch the snapshot.
        protect_run(run, secrets, executor_inputs={"collection_requests": requests})
    return requests, private.get("runtime_vars_json")


async def prepare_collection_start(
    session: AsyncSession, task: WorkerTask, run: ApiCollectionRun
) -> None:
    repository = ApiCollectionRunRepository(session)
    items = await repository.list_items(run.collection_run_id)
    await _collection_requests(repository, task, run, items, freeze_legacy=True)


async def collection_input_rerun_reason(session: AsyncSession, task: WorkerTask) -> str | None:
    """Use only the persisted snapshot to classify recovery of an expired collection."""
    repository = ApiCollectionRunRepository(session)
    run = await repository.get_run(task.run_id)
    if run is None:
        return None
    items = await repository.list_items(run.collection_run_id)
    try:
        await _collection_requests(repository, task, run, items)
    except CollectionInputUnavailable as exc:
        return exc.message
    return None


async def build_snapshot(
    session: AsyncSession, task: WorkerTask, context: ApiWorkerContext
) -> dict[str, Any]:
    if not context.collection_run_id:
        case_run = await session.scalar(select(ApiCaseRun).where(ApiCaseRun.run_id == task.run_id))
        return {
            "taskType": task.task_type,
            "caseRun": await api_case_worker_snapshot(session, task, case_run, context),
        }

    repository = ApiCollectionRunRepository(session)
    run = await repository.get_run(context.collection_run_id)
    if run is None:
        raise ErrNotFound()
    items = await repository.list_items(run.collection_run_id)
    requests, runtime_vars = await _collection_requests(repository, task, run, items)
    scenario = task.required_capability == API_SCENARIO_CAPABILITY
    legacy_items = [item for item in items if "case_name" not in requests[item.item_id]]
    legacy_cases = await repository.legacy_snapshot_cases(
        run.collection_id, list({item.case_id for item in legacy_items})
    )
    legacy_rules = await api_execution_rules(
        session,
        list({item.case_id for item in legacy_items if not requests[item.item_id].get("scenario")}),
    )

    snapshot_items = []
    for item in items:
        frozen = requests[item.item_id]
        legacy_case = legacy_cases.get(item.case_id)
        rules = frozen.get("scenario") or frozen.get("rules") or legacy_rules[item.case_id]
        snapshot_items.append(
            {
                "itemId": item.item_id,
                "continueOnFailure": item.continue_on_failure,
                "enabled": frozen.get(
                    "enabled",
                    scenario or (legacy_case.enabled if legacy_case is not None else True),
                ),
                "caseName": frozen.get("case_name", legacy_case.name if legacy_case else ""),
                "orderNo": item.order_no,
                "caseRun": {
                    "taskId": task.task_id,
                    "runId": "",
                    "collectionRunId": run.collection_run_id,
                    "collectionId": run.collection_id,
                    "caseId": item.case_id,
                    "environmentId": run.environment_id,
                    "request": frozen["request"],
                    "requestTemplate": frozen["template"],
                    "runtimeVarsJson": json_text(frozen.get("runtime_vars", runtime_vars) or {}),
                    **rules,
                },
            }
        )
    return {
        "taskType": task.task_type,
        "collectionRun": {
            "taskId": task.task_id,
            "runId": task.run_id,
            "collectionRunId": run.collection_run_id,
            "collectionId": run.collection_id,
            "environmentId": run.environment_id,
            "items": snapshot_items,
        },
    }


async def complete_run(
    session: AsyncSession,
    task: WorkerTask,
    body: WorkerTaskEventRequest,
    *,
    system_message: bool = False,
) -> None:
    status = final_run_status(body.status)
    if task.task_type == "api_collection_run":
        run = await session.scalar(
            select(ApiCollectionRun).where(ApiCollectionRun.collection_run_id == task.run_id)
        )
        if run:
            await reconcile_item_counts(session, run)
            success_count = run.success_count
            failed_count = run.failed_count
            error_count = run.error_count
            skipped_count = run.skipped_count
            if status in {RunStatus.CANCELED.value, RunStatus.FAILED.value}:
                run.status = status
            elif (
                status == RunStatus.ERROR.value
                and success_count == 0
                and failed_count == 0
                and error_count == 0
            ):
                run.status = RunStatus.ERROR.value
            elif error_count > 0:
                run.status = RunStatus.ERROR.value
            elif failed_count > 0:
                run.status = RunStatus.FAILED.value
            else:
                run.status = RunStatus.SUCCESS.value
            run.error_message = body.error_message or ""
            if not run.error_message:
                parts = []
                if failed_count:
                    parts.append(f"{failed_count}个用例失败")
                if error_count:
                    parts.append(f"{error_count}个用例异常")
                if skipped_count:
                    parts.append(f"{skipped_count}个用例跳过")
                run.error_message = "，".join(parts)
            run.finished_at = parse_event_time(body.finished_at) or datetime.now(UTC)
            if body.duration_ms is not None:
                run.duration_ms = body.duration_ms
            # System messages contain no Worker data. Keep the input ledger
            # untouched even if it could not be opened for delivery.
            if not system_message:
                protect_run(run, [])
    else:
        run = await session.scalar(select(ApiCaseRun).where(ApiCaseRun.run_id == task.run_id))
        if run:
            run.status = status
            run.request_snapshot_json = (
                body.request or body.snapshot_json or run.request_snapshot_json
            )
            run.response_snapshot_json = body.response or run.response_snapshot_json
            run.runtime_vars_json = body.runtime_vars_json or run.runtime_vars_json
            run.extract_results_json = body.extract_results or run.extract_results_json
            secrets = await save_extracted_environment_vars(
                session, run.environment_id, body.extract_results, actor=run.trigger_user_id
            )
            run.assert_results_json = (
                body.assert_results or body.step_results or run.assert_results_json
            )
            run.error_message = body.error_message or ""
            run.finished_at = parse_event_time(body.finished_at) or datetime.now(UTC)
            if body.duration_ms is not None:
                run.duration_ms = body.duration_ms
            protect_run(run, secrets)


async def start_item(
    repository: WorkerTaskRepository, task: WorkerTask, item_id: str, body: WorkerTaskEventRequest
) -> None:
    if task.task_type != "api_collection_run":
        raise ErrBadRequest()
    item = await repository.get_api_item(item_id)
    if item is None:
        raise ErrNotFound()
    if getattr(item, "collection_run_id", task.run_id) != task.run_id:
        raise ErrBadRequest()
    start_suite_item(task, item, body)


async def complete_item(
    repository: WorkerTaskRepository,
    task: WorkerTask,
    item_id: str,
    body: WorkerTaskEventRequest,
    *,
    id_factory: Callable[[], str] = new_id,
) -> str:
    if task.task_type != "api_collection_run":
        raise ErrBadRequest()
    status = ensure_final_status(body.status, ITEM_RESULT_STATUSES)
    item = await repository.get_api_item(item_id)
    if item is None:
        raise ErrNotFound()
    if getattr(item, "collection_run_id", task.run_id) != task.run_id:
        raise ErrBadRequest()
    if body.case_id and body.case_id != item.case_id:
        logger.warning(
            "API collection item caseId mismatch task_id=%r run_id=%r item_id=%r "
            "worker_id=%r case_id=%r",
            task.task_id,
            task.run_id,
            item.item_id,
            task.worker_id,
            item.case_id,
            extra={
                "task_domain": "api",
                "task_id": task.task_id,
                "run_id": task.run_id,
                "item_id": item.item_id,
                "worker_id": task.worker_id,
                "case_id": item.case_id,
            },
        )
        raise AppError(400, "回传 caseId 与集合执行条目不一致", 400)
    if not can_complete_suite_item(task, item):
        # Stop already closed this item; a late completion is a no-op.
        return item.status
    collection_run = await repository.get_api_collection_run(item.collection_run_id)
    if collection_run is None:
        raise ErrNotFound()
    if getattr(collection_run, "status", "") in RUN_TERMINAL_STATUSES:
        return item.status
    item.status = status
    started_at = parse_event_time(body.started_at) or item.started_at
    finished_at = parse_event_time(body.finished_at) or datetime.now(UTC)
    case_run = ApiCaseRun(
        run_id=id_factory(),
        collection_run_id=item.collection_run_id,
        case_id=item.case_id,
        collection_id=collection_run.collection_id,
        project_id=collection_run.project_id,
        requirement_id=collection_run.requirement_id,
        requirement_name=collection_run.requirement_name,
        sprint_id=collection_run.sprint_id,
        sprint_name=collection_run.sprint_name,
        environment_id=collection_run.environment_id,
        trigger_user_id=collection_run.trigger_user_id,
        trigger_type="collection",
        status=item.status,
        request_snapshot_json=body.request or {},
        response_snapshot_json=body.response or {},
        runtime_vars_json=body.runtime_vars_json or {},
        extract_results_json=body.extract_results or [],
        assert_results_json=body.assert_results or body.step_results or [],
        error_message=body.error_message or "",
        started_at=started_at,
        finished_at=finished_at,
        duration_ms=body.duration_ms or 0,
    )
    repository.add(case_run)
    secrets = await save_extracted_environment_vars(
        repository.session,
        collection_run.environment_id,
        body.extract_results,
        actor=collection_run.trigger_user_id,
    )
    secrets.extend(private_payload(collection_run).get("secrets", []))
    protect_run(case_run, secrets)
    protect_run(collection_run, secrets)
    item.case_run_id = case_run.run_id
    item.started_at = started_at
    item.error_message = redact(body.error_message or "", secrets)
    item.finished_at = finished_at
    if body.duration_ms is not None:
        item.duration_ms = body.duration_ms
    add_item_result_count(collection_run, status)
    return item.status


async def mark_claimed(
    repository: WorkerTaskRepository, task: WorkerTask, context: ApiWorkerContext
) -> None:
    run: ApiCaseRun | ApiCollectionRun | None
    if not isinstance(context, ApiWorkerContext):
        raise ErrBadRequest()
    if context.collection_run_id:
        run = await repository.get_api_collection_run(context.collection_run_id)
    else:
        run = await repository.get_api_run(task.run_id)
    if run is None:
        raise ErrNotFound()
    run.status = RunStatus.QUEUED.value


async def mark_started(
    repository: WorkerTaskRepository, task: WorkerTask, started_at: datetime | None
) -> None:
    run: ApiCaseRun | ApiCollectionRun | None
    if task.task_type == "api_collection_run":
        run = await repository.get_api_collection_run(task.run_id)
    else:
        run = await repository.get_api_run(task.run_id)
    if run:
        run.status = RunStatus.RUNNING.value
        if getattr(run, "started_at", None) is None:
            run.started_at = started_at or datetime.now(UTC)
