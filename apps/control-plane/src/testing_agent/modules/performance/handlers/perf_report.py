from fastapi import Depends, Query
from pydantic import AwareDatetime

from testing_agent.api.deps import get_current_user_id, get_perf_run_service
from testing_agent.core.config import Settings, get_settings
from testing_agent.core.errors import success_payload
from testing_agent.services.perf_report import metrics, report
from testing_agent.services.perf_run import PerfRunService


async def get_report(
    run_id: str,
    user_id: str = Depends(get_current_user_id),
    service: PerfRunService = Depends(get_perf_run_service),
    settings: Settings = Depends(get_settings),
) -> dict:
    return success_payload(await report(service, user_id, run_id, settings))


async def get_metrics(
    run_id: str,
    start: AwareDatetime | None = Query(None, alias="from"),
    end: AwareDatetime | None = Query(None, alias="to"),
    steps: list[str] = Query(default=[], alias="stepId"),
    limit: int = Query(600, alias="maxPoints", ge=60, le=600),
    user_id: str = Depends(get_current_user_id),
    service: PerfRunService = Depends(get_perf_run_service),
    settings: Settings = Depends(get_settings),
) -> dict:
    return success_payload(
        await metrics(service, settings, user_id, run_id, start, end, steps, limit)
    )
