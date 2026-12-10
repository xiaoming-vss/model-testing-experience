from __future__ import annotations

import json
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, WithJsonSchema, field_validator, model_validator
from pydantic.alias_generators import to_camel

from testing_agent.core.worker_identity import TASK_ID_LIMIT, WORKER_ID_LIMIT
from testing_agent.schemas.common import StrictRequest
from testing_agent.schemas.generation_candidates import FrozenCandidateInput


def parse_json_object(value: Any) -> dict[str, Any] | None:
    if value is None or isinstance(value, dict):
        return value
    if isinstance(value, str):
        if not value.strip():
            return {}
        parsed = json.loads(value)
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Input should be a valid dictionary or JSON object string")


def accept_worker_json_text(value: Any) -> Any:
    if isinstance(value, str):
        if not value.strip():
            return {}
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return value
    return value


class WorkerClaimRequest(StrictRequest):
    worker_id: str = Field()
    capabilities: list[str] = Field(default_factory=list, max_length=32)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class WorkerClaimPayload(BaseModel):
    task_id: str = Field()
    task_type: str = Field()
    run_id: str = Field()
    domain: str | None = None
    suite_id: str | None = Field(default=None)
    case_id: str | None = Field(default=None)
    collection_run_id: str | None = Field(default=None)
    collection_id: str | None = Field(default=None)
    generate_task_id: str | None = Field(default=None)
    project_id: str | None = Field(default=None)
    sprint_id: str | None = Field(default=None)
    requirement_id: str | None = Field(default=None)
    llm_connection_id: str | None = Field(default=None)
    status: str | None = None
    checkpoint_enabled: bool | None = Field(default=None)
    current_stage: str | None = Field(default=None)
    config_json: str | None = Field(default=None)
    lease_seconds: int | None = Field(default=None)
    lease_proof: str | None = Field(default=None, exclude_if=lambda value: value is None)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class WorkerSnapshotResponse(BaseModel):
    task_type: str | None = Field(default=None)
    candidate_protocol: Literal["single-current/1"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    candidate_input: FrozenCandidateInput | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def validate_candidate_protocol(self) -> WorkerSnapshotResponse:
        if (self.candidate_protocol is None) != (self.candidate_input is None):
            raise ValueError("candidate protocol and frozen input must occur together")
        return self

    model_config = ConfigDict(
        populate_by_name=True,
        extra="allow",
        json_schema_extra={"additionalProperties": False},
        alias_generator=to_camel,
    )


class WorkerTaskAckResponse(BaseModel):
    task_id: str = Field()
    worker_id: str | None = Field(default=None)
    status: str | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class WorkerItemAckResponse(WorkerTaskAckResponse):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
    item_id: str = Field()


class WorkerLlmCredentialsResponse(BaseModel):
    task_id: str = Field()
    connection_id: str | None = Field(default=None)
    base_url: str = Field()
    model_id: str = Field()
    api_key: str = Field()
    organization: str = ""

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class WorkerGitlabCredentialItem(BaseModel):
    connection_id: str = Field()
    base_url: str = Field()
    access_token: str = Field()
    repository_ids: list[str] = Field(default_factory=list)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class WorkerGitlabCredentialsResponse(BaseModel):
    task_id: str = Field()
    bindings: list[Any] = Field(default_factory=list)
    credentials: list[WorkerGitlabCredentialItem] = Field(default_factory=list)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class WorkerProgressRequest(StrictRequest):
    worker_id: str = Field()
    task_id: str | None = Field(default=None)
    run_id: str | None = Field(default=None)
    current_stage: str | None = Field(default=None)
    stage_status: str | None = Field(default=None)
    config_json: Any | None = Field(default=None)
    result_yaml: str | None = Field(default=None)
    output_yaml: str | None = Field(default=None)
    result_summary_json: Any | None = Field(default=None)
    error_message: str | None = Field(default=None)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    _accept_config_json = field_validator("config_json", mode="before")(accept_worker_json_text)
    _parse_result_summary_json = field_validator("result_summary_json", mode="before")(
        accept_worker_json_text
    )


class WorkerTaskEventRequest(StrictRequest):
    trace_path: str | None = None
    worker_id: str = Field()
    task_id: str | None = Field(default=None)
    run_id: str | None = Field(default=None)
    collection_run_id: str | None = Field(default=None)
    collection_id: str | None = Field(default=None)
    case_id: str | None = Field(default=None)
    started_at: str | None = Field(default=None)
    heartbeat_at: str | None = Field(default=None)
    finished_at: str | None = Field(default=None)
    status: str | None = None
    success: bool | None = None
    error_message: str | None = Field(default=None)
    duration_ms: int | None = Field(default=None)
    snapshot_json: Any | None = Field(default=None)
    step_results: list[Any] | None = Field(default=None)
    request: Any | None = None
    response: Any | None = None
    runtime_vars_json: Any | None = Field(default=None)
    extract_results: list[Any] | None = Field(default=None)
    assert_results: list[Any] | None = Field(default=None)
    config_json: Any | None = Field(default=None)
    result_yaml: str | None = Field(default=None)
    output_yaml: str | None = Field(default=None)
    result_summary_json: Any | None = Field(default=None)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    _parse_snapshot_json = field_validator("snapshot_json", mode="before")(parse_json_object)
    _parse_runtime_vars_json = field_validator("runtime_vars_json", mode="before")(
        parse_json_object
    )
    _accept_config_json = field_validator("config_json", mode="before")(accept_worker_json_text)
    _accept_result_summary_json = field_validator("result_summary_json", mode="before")(
        accept_worker_json_text
    )


class AiWorkerProgressRequest(StrictRequest):
    """Progress reported by the AI worker for one dispatched attempt."""

    worker_id: str = Field()
    task_id: str | None = Field(default=None)
    attempt_id: str | None = Field(default=None)
    current_stage: str | None = Field(default=None)
    stage_status: str | None = Field(default=None)
    config_json: Any | None = Field(default=None)
    result_yaml: str | None = Field(default=None)
    output_yaml: str | None = Field(default=None)
    result_summary_json: Any | None = Field(default=None)
    error_message: str | None = Field(default=None)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    _accept_config_json = field_validator("config_json", mode="before")(accept_worker_json_text)
    _parse_result_summary_json = field_validator("result_summary_json", mode="before")(
        accept_worker_json_text
    )


class AiWorkerTaskEventRequest(StrictRequest):
    """Lifecycle event reported by the AI worker for one dispatched attempt."""

    trace_path: str | None = None
    worker_id: str = Field()
    task_id: str | None = Field(default=None)
    attempt_id: str | None = Field(default=None)
    started_at: str | None = Field(default=None)
    heartbeat_at: str | None = Field(default=None)
    finished_at: str | None = Field(default=None)
    status: str | None = None
    success: bool | None = None
    error_message: str | None = Field(default=None)
    duration_ms: int | None = Field(default=None)
    snapshot_json: Any | None = Field(default=None)
    step_results: list[Any] | None = Field(default=None)
    request: Any | None = None
    response: Any | None = None
    config_json: Any | None = Field(default=None)
    result_yaml: str | None = Field(default=None)
    output_yaml: str | None = Field(default=None)
    result_summary_json: Any | None = Field(default=None)

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)

    _parse_snapshot_json = field_validator("snapshot_json", mode="before")(parse_json_object)
    _accept_config_json = field_validator("config_json", mode="before")(accept_worker_json_text)
    _accept_result_summary_json = field_validator("result_summary_json", mode="before")(
        accept_worker_json_text
    )


class AiWorkerClaimPayload(BaseModel):
    task_id: str = Field()
    task_type: str = Field()
    attempt_id: str = Field()
    domain: str | None = None
    generate_task_id: str | None = Field(default=None)
    project_id: str | None = Field(default=None)
    sprint_id: str | None = Field(default=None)
    requirement_id: str | None = Field(default=None)
    llm_connection_id: str | None = Field(default=None)
    status: str | None = None
    checkpoint_enabled: bool | None = Field(default=None)
    current_stage: str | None = Field(default=None)
    config_json: str | None = Field(default=None)
    lease_seconds: int | None = Field(default=None)
    lease_proof: str | None = Field(default=None, exclude_if=lambda value: value is None)

    checkpoint_delivery_version: Literal[1] | None = None
    heartbeat_ack_version: Literal[1] | None = None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class AiHeartbeatAck(BaseModel):
    task_id: str
    worker_id: str
    renewed: bool
    terminal: bool
    lease_expires_at: datetime | None

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


CheckpointJsonObject = Annotated[
    dict[str, Any], WithJsonSchema({"type": "object", "additionalProperties": {}})
]


class AiCheckpointRequest(StrictRequest):
    model_config = ConfigDict(populate_by_name=True)

    worker_id: str = Field(alias="workerId", min_length=1, max_length=WORKER_ID_LIMIT)
    task_id: str = Field(alias="taskId", min_length=1, max_length=TASK_ID_LIMIT)
    attempt_id: str = Field(alias="attemptId", min_length=1, max_length=TASK_ID_LIMIT)
    config_json: CheckpointJsonObject = Field(alias="configJson")
    result_summary_json: CheckpointJsonObject | None = Field(
        default=None, alias="resultSummaryJson"
    )


class AiCheckpointAck(BaseModel):
    task_id: str
    attempt_id: str
    stage: str
    payload_digest: str
    accepted: Literal[True] = True
    replayed: bool

    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)
