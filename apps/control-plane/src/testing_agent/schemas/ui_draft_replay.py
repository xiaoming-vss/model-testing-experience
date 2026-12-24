from typing import Any

from pydantic import Field, JsonValue

from testing_agent.schemas.generation_candidates import CandidateContract, Identifier


class UiDraftReplayRequest(CandidateContract):
    attempt_id: Identifier
    function_case_id: Identifier
    case_name: str = Field(min_length=1, max_length=255)
    steps_json: list[dict[str, JsonValue]] = Field(min_length=1)
    timeout_ms: int = Field(default=180000, gt=0)


class UiEnvironmentResolveRequest(CandidateContract):
    names: list[str] = Field(max_length=200)


class UiDraftCreated(CandidateContract):
    run_id: Identifier
    worker_task_id: Identifier
    status: str


class UiDraftResult(CandidateContract):
    run_id: Identifier
    status: str
    duration_ms: int
    error_message: str
    trace_path: str
    step_results: list[Any]
    used_variables: list[Any]
