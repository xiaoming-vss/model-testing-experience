"""Read the current requirement-chain candidate overview."""

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.core.utc import as_utc
from testing_agent.domain.api_interface_config import InterfaceConfigSelection
from testing_agent.domain.generation_chain import (
    API_INTERFACE_CONFIG,
    CHAIN_LABELS,
    continuation_stage,
    stage_label,
    stage_names,
    upstream_stages,
)
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.repositories.generation_candidate_view import read_candidate_chain_status
from testing_agent.schemas.generation_chain import (
    ChainStageState,
    ChainStageView,
    GenerationChainView,
)
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.api_interface_config_state import interface_configuration_state
from testing_agent.services.stage_storage.module_progress import (
    module_progress_view,
    preparation_view,
)


async def build_chain_view(
    session: AsyncSession,
    requirement_id: str,
    kind: DesignKind,
    task: AiGenerateTask | None,
) -> GenerationChainView:
    """Caller validates requirement and task access before calling this function."""
    stages = stage_names(kind)
    candidate_rows = (
        await read_candidate_chain_status(
            session, requirement_id=requirement_id, kind=kind, task_id=task.task_id
        )
        if task is not None
        else []
    )
    if candidate_rows is None:
        raise dynamic_error(ErrBadRequest, "生成链未绑定候选工作区，请重新创建设置")
    by_stage = {row.stage: row for row in candidate_rows}
    configuration = (
        await interface_configuration_state(session, requirement_id)
        if API_INTERFACE_CONFIG in stages
        else None
    )
    candidate_stages = []
    for index, name in enumerate(stages):
        row = by_stage.get(name)
        config = configuration if name == API_INTERFACE_CONFIG else None
        match_id = config.active_match_id if config else None
        capture, captured_at = (
            config.latest_capture if config and config.latest_capture else (None, None)
        )
        # Local edits and capture executions have separate attempt histories.
        capture_is_latest = bool(
            captured_at
            and (
                not row
                or not row.last_attempt_at
                or as_utc(captured_at) >= as_utc(row.last_attempt_at)
            )
        )
        has_capture_order = bool(
            capture
            and capture.status == "failed"
            and row
            and row.observed_capture_failure_id is not None
        )
        if capture and row and has_capture_order:
            capture_is_latest = row.observed_capture_failure_id != capture.attempt_id
        attempt_id = row.last_attempt_id if row else None
        attempt_status = row.last_status if row else None
        error = row.last_error if row else None
        error_code = ""
        attempt_at = row.last_attempt_at if row else None
        if capture and capture_is_latest:
            attempt_id, attempt_status = capture.attempt_id, capture.status
            error, error_code, attempt_at = capture.error_message, capture.error_code, captured_at
        state: ChainStageState
        failed_after_adoption = bool(
            attempt_status in {"failed", "error"}
            and (
                (has_capture_order and capture_is_latest)
                or not row
                or not row.confirmed_at
                or not attempt_at
                or as_utc(attempt_at) >= as_utc(row.confirmed_at)
            )
        )
        if match_id or (row and row.active_attempt_id):
            state = "running"
        elif failed_after_adoption:
            state = "failed"
        elif row and row.current_candidate_id:
            state = "invalid" if row.invalidated_at else "approved"
        elif row and row.candidate_count:
            state = "draft"
        else:
            state = "not_started"
        interface_count = None
        if (
            name == API_INTERFACE_CONFIG
            and row
            and row.current_candidate_id
            and row.interface_content
        ):
            try:
                selection = InterfaceConfigSelection.model_validate_json(row.interface_content)
                interface_count = len(set(selection.interface_ids))
            except ValidationError:
                pass
        candidate_stages.append(
            ChainStageView(
                stage=name,
                interface_count=interface_count,
                label=stage_label(kind, name),
                order=index,
                state=state,
                active_run_id=match_id
                if capture and match_id == capture.attempt_id
                else (row.active_attempt_id or "" if row else ""),
                error_code=error_code if state == "failed" else "",
                error_message=(error or "") if state == "failed" else "",
                failure_run_id=(attempt_id or "") if state == "failed" else "",
                failed_at=attempt_at if state == "failed" else None,
                review_draft_available=bool(
                    state == "failed"
                    and row
                    and name == "detailed_cases"
                    and getattr(row.module_attempt, "output_format", None) == "review_draft"
                ),
                blocked_reason=(
                    config.auto_capture_blocked(has_current=bool(row and row.current_candidate_id))
                    or ""
                    if config
                    else ""
                ),
                module_generation=module_progress_view(row.module_attempt) if row else None,
                case_preparation=preparation_view(row.module_attempt) if row else None,
                continuation_stage=continuation_stage(kind, name),
                upstream_stages=list(upstream_stages(kind, name)),
            )
        )
    active = any(stage.state == "running" for stage in candidate_stages)
    return GenerationChainView(
        kind=kind,
        label=CHAIN_LABELS[kind],
        configured=task is not None,
        candidate_mode=task is not None,
        task_id=task.task_id if task else "",
        active=active,
        busy=active,
        pending_candidate_count=sum(
            max(0, row.candidate_count - int(bool(row.current_candidate_id)))
            for row in candidate_rows
        ),
        stages=candidate_stages,
    )
