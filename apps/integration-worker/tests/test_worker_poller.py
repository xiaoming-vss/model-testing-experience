import asyncio
import logging
from types import SimpleNamespace

import pytest

from testing_agent_integration_worker.core.errors import ControlPlaneError, LeaseLost
from testing_agent_integration_worker.schemas.job import ClaimJob
from testing_agent_integration_worker.services.bug_sync import BugWorkflow
from testing_agent_integration_worker.worker.poller import Poller

LOGGER = "testing_agent_integration_worker.worker.poller"


class ControlPlane:
    """Return one job, then end the poll loop the way a shutdown does."""

    def __init__(self, job):
        self.job = job
        self.claims = 0
        self.poller = None

    async def claim(self, worker_id, request_id):
        self.claims += 1
        if self.claims > 1:
            self.poller.stop_event.set()
            return SimpleNamespace(job=None)
        return SimpleNamespace(job=self.job)

    async def heartbeat(self, *_):
        return 60


async def _replay_evidence():
    return None


def _noop():
    return None


def build_poller(workflow):
    claim = ClaimJob(
        jobId="job",
        jobStatus="claimed",
        taskType="zentao_bug_sync",
        protocolVersion=1,
        workerId="worker",
        claimGeneration=1,
        runtimeGeneration="epoch",
        leaseSeconds=60,
    )
    control_plane = ControlPlane(claim)
    settings = SimpleNamespace(
        lease_margin_seconds=0,
        heartbeat_interval_seconds=10,
        poll_interval_seconds=0.01,
        shutdown_grace_seconds=0.01,
    )
    poller = Poller(
        control_plane,
        SimpleNamespace(run=workflow),
        SimpleNamespace(replay_evidence=_replay_evidence),
        settings,
        SimpleNamespace(progress=_noop, stop=_noop),
    )
    control_plane.poller = poller
    return poller


def job_records(caplog):
    return [
        record
        for record in caplog.records
        if record.name == LOGGER and "Job stopped" in record.message
    ]


async def test_lease_lost_is_a_warning_without_traceback(caplog):
    async def lose_lease(execution):
        raise LeaseLost()

    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        await build_poller(lose_lease).run()

    (record,) = job_records(caplog)
    assert record.levelno == logging.WARNING
    assert record.exc_info is None
    assert record.message.endswith("error=LeaseLost")


async def test_exhausted_shutdown_grace_is_a_warning_without_traceback(caplog):
    started = asyncio.Event()

    async def block(execution):
        started.set()
        await asyncio.Event().wait()

    poller = build_poller(block)
    run = asyncio.create_task(poller.run())
    await started.wait()
    poller.stop_event.set()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        await run
    assert poller.execution is None

    (record,) = job_records(caplog)
    assert record.levelno == logging.WARNING
    assert record.exc_info is None
    assert record.message.endswith("error=TimeoutError")


async def test_unknown_job_error_keeps_the_error_level_and_traceback(caplog):
    async def crash(execution):
        raise RuntimeError("private-marker")

    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        await build_poller(crash).run()

    (record,) = job_records(caplog)
    assert record.levelno == logging.ERROR
    assert record.exc_info is None
    assert "error=RuntimeError" in record.message
    assert "in crash" in record.message
    assert "private-marker" not in caplog.text


async def test_cancel_polling_waits_for_workflow_and_heartbeat():
    started = asyncio.Event()
    finished = asyncio.Event()

    async def block(execution):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            finished.set()

    poller = build_poller(block)
    run = asyncio.create_task(poller.run())
    await started.wait()
    run.cancel()
    with pytest.raises(asyncio.CancelledError):
        await run
    assert finished.is_set()
    assert poller.execution is None


@pytest.mark.parametrize("phase", ["replay", "claim"])
async def test_stop_during_recovery_or_claim_never_starts_workflow(phase):
    async def unexpected(execution):
        pytest.fail("workflow started after shutdown")

    poller = build_poller(unexpected)
    if phase == "replay":

        async def replay():
            poller.stop()

        poller.steps.replay_evidence = replay
    else:
        claim = poller.control_plane.claim

        async def stop_on_claim(*args):
            poller.stop()
            return await claim(*args)

        poller.control_plane.claim = stop_on_claim
    await poller.run()
    assert poller.control_plane.claims == int(phase == "claim")


@pytest.mark.parametrize(
    "job_id,task_type", [("other", "zentao_bug_sync"), ("job", "zentao_bug_fields_update")]
)
async def test_mismatched_job_input_stops_before_access(job_id, task_type):
    async def read_input(*args):
        return SimpleNamespace(job_id=job_id, task_type=task_type)

    workflow = BugWorkflow(SimpleNamespace(input=read_input), None, None)
    execution = SimpleNamespace(
        claim=build_poller(None).control_plane.job, window=SimpleNamespace(active=lambda: True)
    )
    with pytest.raises(ControlPlaneError) as caught:
        await workflow.run(execution)
    assert caught.value.status == 502
