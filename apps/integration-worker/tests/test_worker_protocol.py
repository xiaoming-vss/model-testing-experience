import json
from unittest.mock import AsyncMock, Mock, call

import httpx
import pytest
from pydantic import ValidationError

from testing_agent_integration_worker.core.config import ControlPlaneSettings
from testing_agent_integration_worker.core.errors import ControlPlaneError
from testing_agent_integration_worker.repositories.control_plane import ControlPlaneRepository
from testing_agent_integration_worker.repositories.evidence import Evidence, EvidenceRepository
from testing_agent_integration_worker.schemas.job import Identity
from testing_agent_integration_worker.schemas.step import RemoteResult, ResultEvent
from testing_agent_integration_worker.services.step_execution import (
    RECOVERY_BATCH_SIZE,
    StepExecution,
)


async def test_response_loss_reuses_the_exact_claim_request():
    requests = []

    async def handle(request):
        requests.append(json.loads(request.content))
        if len(requests) == 1:
            raise httpx.ReadTimeout("private-upstream-error", request=request)
        return httpx.Response(200, json={"job": None})

    repository = ControlPlaneRepository(
        ControlPlaneSettings(base_url="http://cp.test", worker_token="key"),
        transport=httpx.MockTransport(handle),
    )
    try:
        assert (await repository.claim("worker", "same-request")).job is None
        assert requests[0] == requests[1]
    finally:
        await repository.close()


async def test_http_rejection_does_not_echo_private_body_or_retry():
    count = []

    async def handle(request):
        count.append(1)
        return httpx.Response(403, text="private-body-and-token")

    repository = ControlPlaneRepository(
        ControlPlaneSettings(base_url="http://cp.test", worker_token="key"),
        transport=httpx.MockTransport(handle),
    )
    with pytest.raises(ControlPlaneError) as error:
        await repository.claim("worker", "request")
    await repository.close()
    assert len(count) == 1 and "private-body" not in str(error.value)


def test_result_outbox_survives_restart_and_rejects_access_material(tmp_path):
    path = tmp_path / "evidence.json"
    repository = EvidenceRepository(path)
    event = ResultEvent(
        workerId="worker",
        claimGeneration=1,
        runtimeGeneration="epoch",
        eventId="event",
        operationId="operation",
        status="succeeded",
        result=RemoteResult(remoteBugId=50),
    )
    repository.record(Evidence(jobId="job", stepKey="create_bug", event=event))
    restored = EvidenceRepository(path)
    assert restored.items["event"].event == event
    assert path.stat().st_mode & 0o777 == 0o600
    restored.acknowledge("event")
    assert EvidenceRepository(path).items == {}
    with pytest.raises(ValidationError):
        Evidence.model_validate(
            {
                "jobId": "job",
                "stepKey": "create_bug",
                "event": event.model_dump(by_alias=True),
                "token": "private",
            }
        )


@pytest.mark.parametrize(
    "operation,body",
    [
        ("access", '{"token":"private-marker"}'),
        ("heartbeat", '{"jobId":"other","leaseSeconds":30}'),
        ("heartbeat", '{"jobId":"job","leaseSeconds":1e999}'),
        ("heartbeat", '{"jobId":"job","leaseSeconds":true}'),
    ],
)
async def test_invalid_responses_are_rejected_without_echoing_input(operation, body):
    repository = ControlPlaneRepository(
        ControlPlaneSettings(base_url="http://cp.test", worker_token="key"),
        transport=httpx.MockTransport(lambda _: httpx.Response(200, text=body)),
    )
    try:
        identity = Identity(workerId="worker", claimGeneration=1, runtimeGeneration="epoch")
        with pytest.raises(ControlPlaneError) as caught:
            await getattr(repository, operation)("job", identity)
        assert caught.value.status == 502
        assert "private-marker" not in str(caught.value)
    finally:
        await repository.close()


def pending_event(index):
    return Evidence(
        jobId="job",
        stepKey="create_bug",
        event=ResultEvent(
            workerId="worker",
            claimGeneration=2,
            runtimeGeneration="epoch",
            eventId=str(index),
            operationId=f"operation-{index}",
            status="unknown",
            result=RemoteResult(errorCode="remote_uncertain"),
        ),
    )


@pytest.mark.parametrize("statuses", [[422], [409, 403]])
async def test_permanent_rejection_archives_original_event_once(tmp_path, statuses):
    path = tmp_path / "evidence.json"
    item = pending_event(1)
    cp = Mock(result=AsyncMock(side_effect=[ControlPlaneError(code) for code in statuses]))
    steps = StepExecution(cp, None, EvidenceRepository(path))
    with pytest.raises(ControlPlaneError):
        await steps.report(item)
    await StepExecution(cp, None, EvidenceRepository(path)).replay_evidence()
    assert cp.result.await_count == len(statuses)
    (archive,) = (tmp_path / "quarantined").glob("*.json")
    assert archive.stat().st_mode & 0o777 == 0o600
    assert EvidenceRepository(archive).items == {"1": item}
    assert not EvidenceRepository(path).items


@pytest.mark.parametrize("status", [0, 408, 425, 429, 503])
async def test_recovery_rotates_bounded_batch_and_preserves_transient_events(tmp_path, status):
    path = tmp_path / "evidence.json"
    repo = EvidenceRepository(path)
    items = [pending_event(i) for i in range(RECOVERY_BATCH_SIZE + 1)]
    for item in items:
        repo.record(item)
    cp = Mock(result=AsyncMock(side_effect=ControlPlaneError(status)))
    steps = StepExecution(cp, None, repo)
    await steps.replay_evidence()
    assert cp.result.await_count == RECOVERY_BATCH_SIZE
    assert EvidenceRepository(path).items == repo.items
    cp.result.reset_mock()
    cp.result.side_effect = [ControlPlaneError(422)] + [{}] * (RECOVERY_BATCH_SIZE - 1)
    await steps.replay_evidence()
    assert cp.result.await_args_list[0] == call("job", "create_bug", items[-1].event, evidence=True)
    assert list(EvidenceRepository(path).items.values()) == [items[-2]]
    (archive,) = (tmp_path / "quarantined").glob("*.json")
    assert list(EvidenceRepository(archive).items.values()) == [items[-1]]
