"""Create queue rows for both manual runs and serial suite children."""

from testing_agent.core.sid import new_id
from testing_agent.models.perf_run import PerfRun
from testing_agent.models.worker_task import WorkerTask
from testing_agent.services.perf_case_spec import frozen_spec_version


def perf_task(run: PerfRun) -> WorkerTask:
    # Public spec keys and values may have been redacted. Use the frozen case.
    version = (run.spec_json or {}).get("specVersion")
    if version not in ("1.0", "1.1"):
        version = frozen_spec_version(run.case_yaml)
    return WorkerTask(
        project_id=run.project_id,
        domain="perf",
        task_id=new_id(),
        task_type="perf_run",
        run_id=run.run_id,
        status="pending",
        required_capability="perf-spec-1.1" if version == "1.1" else None,
    )
