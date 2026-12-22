import pytest
from sqlalchemy import select
from support.ai_execution import db as db  # noqa: F401
from support.ai_execution import seed_task

from testing_agent.core.errors import ErrBadRequest
from testing_agent.domain.worker_context import AiWorkerContext, ApiWorkerContext, UiWorkerContext
from testing_agent.models.api_case import ApiCase
from testing_agent.models.api_case_run import ApiCaseRun
from testing_agent.models.api_collection import ApiCollection
from testing_agent.models.api_collection_run import ApiCollectionRun
from testing_agent.models.ui_test_case import UiTestCase
from testing_agent.models.ui_test_case_run import UiTestCaseRun
from testing_agent.models.ui_test_suite import UiTestSuite
from testing_agent.models.ui_test_suite_run import UiTestSuiteRun
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.worker_context import read_worker_context


def test_ai_context_reads_frozen_connection_without_mutating_queue(db):
    from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
    from testing_agent.models.ai_generation_stage import AiGenerationStage

    seed_task(db)
    stage = AiGenerationStage(id="context-stage", task_id="task", stage="requirement_analysis")
    db.add(stage)
    db.flush()
    attempt = AiGenerationAttempt(
        id="context-attempt",
        stage_id=stage.id,
        attempt_no=1,
        operation="generate",
        worker_task_id="context-worker",
        status="pending",
        input_snapshot_json={"llmConnectionId": "llm"},
    )
    db.add_all(
        [
            attempt,
            WorkerTask(
                domain="ai",
                task_id="context-worker",
                task_type="functional_case_generate",
                run_id=attempt.id,
                status="pending",
            ),
        ]
    )
    db.commit()
    db.expunge_all()
    loaded = db.scalar(select(WorkerTask).where(WorkerTask.task_id == "context-worker"))
    before = dict(loaded.__dict__)
    assert read_worker_context(db, loaded) == AiWorkerContext("task", "llm")
    assert loaded.__dict__ == before
    assert not db.dirty


@pytest.mark.parametrize(
    "domain,task_type,run_id,expected",
    [
        ("api", "api_collection_run", "ac-run", ApiWorkerContext(None, "ac", "ac-run")),
        ("api", "api_case_run", "api-run", ApiWorkerContext("api", "ac", "ac-run")),
        ("ui", "suite_run", "us-run", UiWorkerContext(None, "us")),
        ("ui", "case_run", "ui-run", UiWorkerContext("ui", "us")),
    ],
)
def test_context_resolves_domain_owner_without_adding_queue_fields(
    db, domain, task_type, run_id, expected
):
    seed_task(db)
    db.add_all(
        [
            ApiCollection(collection_id="ac", project_id="p", requirement_id="r", name="API"),
            UiTestSuite(suite_id="us", project_id="p", requirement_id="r", name="UI"),
        ]
    )
    db.flush()
    db.add_all(
        [
            ApiCase(
                case_id="api", collection_id="ac", name="API case", method="GET", url_template="/"
            ),
            UiTestCase(case_id="ui", suite_id="us", name="UI case", steps_json=[]),
        ]
    )
    db.flush()
    db.add_all(
        [
            ApiCollectionRun(
                collection_run_id="ac-run",
                collection_id="ac",
                project_id="p",
                environment_id="",
                trigger_user_id="u",
            ),
            ApiCaseRun(
                run_id="api-run",
                case_id="api",
                collection_id="ac",
                collection_run_id="ac-run",
                project_id="p",
                environment_id="",
                trigger_user_id="u",
            ),
            UiTestSuiteRun(
                suite_run_id="us-run", suite_id="us", project_id="p", trigger_user_id="u"
            ),
            UiTestCaseRun(
                run_id="ui-run", case_id="ui", suite_id="us", project_id="p", trigger_user_id="u"
            ),
        ]
    )
    task = WorkerTask(domain=domain, task_type=task_type, task_id="dispatch", run_id=run_id)
    db.add(task)
    db.commit()
    before = dict(task.__dict__)
    assert read_worker_context(db, task) == expected
    assert task.__dict__ == before
    assert not db.dirty


@pytest.mark.parametrize(
    "domain,expected",
    [
        ("ai", AiWorkerContext(None, None)),
        ("api", ApiWorkerContext(None, None, None)),
        ("ui", UiWorkerContext(None, None)),
    ],
)
def test_missing_execution_has_no_invented_identity(db, domain, expected):
    task = WorkerTask(domain=domain, task_type="case_run", task_id="absent", run_id="absent")
    assert read_worker_context(db, task) == expected


def test_unknown_domain_is_not_treated_as_ui(db):
    task = WorkerTask(domain="unknown", task_type="case_run", task_id="x", run_id="x")
    with pytest.raises(type(ErrBadRequest)):
        read_worker_context(db, task)


def test_claim_payload_uses_context_instead_of_stale_queue_attributes():
    from testing_agent.services.worker_domains.events import task_payload

    task = WorkerTask(
        domain="ui", task_type="case_debug", task_id="dispatch", run_id="run", status="claimed"
    )
    task.suite_id = "stale-suite"
    task.case_id = "stale-case"
    payload = task_payload(task, UiWorkerContext("case", "suite"))
    assert payload["caseId"] == "case"
    assert payload["suiteId"] == "suite"
    assert payload["collectionId"] is None
    assert payload["generateTaskId"] is None
    assert payload["status"] == "claimed"


@pytest.mark.parametrize("domain", ["api", "ui"])
async def test_snapshot_rejects_context_for_another_domain(domain):
    from testing_agent.services.worker import build_snapshot

    task = WorkerTask(domain=domain, task_type="case_debug", task_id="x", run_id="x")
    with pytest.raises(type(ErrBadRequest)):
        await build_snapshot(None, domain, task, context=AiWorkerContext("task", "llm"))


@pytest.mark.parametrize("domain", ["ai", "api"])
@pytest.mark.parametrize("status", ["claimed", "running", "stopping"])
async def test_null_lease_rejects_owner_and_recovers_only_active_tasks(
    db, domain, status, monkeypatch
):
    from unittest.mock import AsyncMock

    from support.ai_execution import AsyncSessionAdapter

    from testing_agent.core.errors import AppError, ErrWorkerLeaseLost
    from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
    from testing_agent.models.ai_generation_stage import AiGenerationStage
    from testing_agent.repositories.worker_task import WorkerTaskRepository
    from testing_agent.schemas.workers import WorkerTaskEventRequest
    from testing_agent.services import worker_task
    from testing_agent.services.worker_domains.read_access import ensure_read_lease
    from testing_agent.services.worker_lease_recovery import WorkerLeaseRecovery

    seed_task(db)
    if domain == "ai":
        db.add(
            AiGenerationStage(
                id="stage", task_id="task", stage="requirement_analysis", active_attempt_id="run"
            )
        )
        db.flush()
        db.add(
            AiGenerationAttempt(
                id="run",
                stage_id="stage",
                attempt_no=1,
                operation="generate",
                worker_task_id="active",
                status="running",
                input_snapshot_json={},
            )
        )
    kind = "functional_case_generate" if domain == "ai" else "api_case_run"
    task = WorkerTask(
        domain=domain,
        task_id="active",
        run_id="run",
        worker_id="holder",
        status=status,
        task_type=kind,
    )
    pending = WorkerTask(
        domain=domain, task_id="waiting", run_id="waiting", status="pending", task_type=kind
    )
    db.add_all([task, pending])
    db.commit()
    repository = WorkerTaskRepository(AsyncSessionAdapter(db))
    monkeypatch.setattr(worker_task, "authorize_execution", AsyncMock())
    with pytest.raises(AppError) as lost:
        await worker_task.WorkerTaskService(repository).heartbeat(
            domain, task.task_id, WorkerTaskEventRequest(worker_id="holder")
        )
    assert lost.value.code == ErrWorkerLeaseLost.code
    assert task.lease_expires_at is None
    with pytest.raises(AppError) as lost:
        ensure_read_lease(task)
    assert lost.value.code == ErrWorkerLeaseLost.code
    recovery = WorkerLeaseRecovery(repository)
    assert await recovery.expire_leases(domain) == 1
    assert task.status in {"failed", "error", "canceled"}
    assert pending.status == "pending"
    assert await recovery.expire_leases(domain) == 0
