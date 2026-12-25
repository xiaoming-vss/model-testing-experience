"""Request adapters for candidate generation, adoption and current imports."""

from dataclasses import asdict

from fastapi import Depends, Request
from fastapi.responses import StreamingResponse

from testing_agent.api.deps import get_current_user_id, get_generation_chain
from testing_agent.api.deps_projects import get_ui_element_service
from testing_agent.core.config import Settings, get_settings
from testing_agent.core.errors import success_payload
from testing_agent.schemas.generation_candidates import (
    CandidateAdoptRequest,
    CandidateChainInitializeRequest,
    CandidateRevisionRequest,
    CandidateRunRequest,
    CurrentImportPreviewRequest,
    CurrentImportRequest,
    UiRecordedRetryRequest,
    UiRecordedRunRequest,
)
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.schemas.ui_element import UiSurfaceElementImportRequest
from testing_agent.services.generation_adoption_application import CandidateAdoptionApplication
from testing_agent.services.generation_candidate_queries import CandidateQueries
from testing_agent.services.generation_chain import GenerationChainService
from testing_agent.services.generation_chain_initialization import CandidateChainInitialization
from testing_agent.services.generation_dispatch_application import CandidateDispatchApplication
from testing_agent.services.generation_import_application import CurrentImportApplication
from testing_agent.services.generation_revision_application import CandidateRevisionApplication
from testing_agent.services.ui_element import UiElementService
from testing_agent.services.ui_recorded_live_stream import authorize_and_stream_recorded_ui_live
from testing_agent.services.ui_surface_element_import import UiSurfaceElementImport


async def initialize_candidate_chain(
    requirement_id: str,
    kind: DesignKind,
    body: CandidateChainInitializeRequest,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    result = await CandidateChainInitialization(service).initialize(
        requirement_id=requirement_id, kind=kind, task_id=body.task_id, actor_id=user_id
    )
    return success_payload(asdict(result))


async def get_current_stage(
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    return success_payload(
        await CandidateQueries(service).current(requirement_id, kind, stage, user_id)
    )


async def get_functional_review_draft(
    requirement_id: str,
    attempt_id: str,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    from testing_agent.services.functional_review_draft import read_draft

    return success_payload(await read_draft(service, requirement_id, user_id, attempt_id))


async def run_candidate_stage(
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    body: CandidateRunRequest,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    result = await CandidateDispatchApplication(service).run(
        requirement_id=requirement_id, kind=kind, stage=stage, request=body, actor_id=user_id
    )
    return success_payload(asdict(result))


async def run_recorded_ui(
    requirement_id: str,
    body: UiRecordedRunRequest,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    return success_payload(
        asdict(await CandidateDispatchApplication(service).record_ui(requirement_id, body, user_id))
    )


async def retry_recorded_ui(
    requirement_id: str,
    candidate_id: str,
    body: UiRecordedRetryRequest,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    return success_payload(
        asdict(
            await CandidateDispatchApplication(service).record_ui(
                requirement_id, body, user_id, candidate_id
            )
        )
    )


async def stream_recorded_ui_live(
    requirement_id: str,
    attempt_id: str,
    request: Request,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
) -> StreamingResponse:
    return await authorize_and_stream_recorded_ui_live(
        service, requirement_id, attempt_id, request, user_id
    )


async def revise_candidate_stage(
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    candidate_id: str,
    body: CandidateRevisionRequest,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    result = await CandidateRevisionApplication(service).run(
        requirement_id=requirement_id,
        kind=kind,
        stage=stage,
        candidate_id=candidate_id,
        request=body,
        actor_id=user_id,
    )
    return success_payload(asdict(result))


async def preview_candidate_adoption(
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    body: CandidateAdoptRequest,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    return success_payload(
        await CandidateAdoptionApplication(service).preview(
            requirement_id=requirement_id, kind=kind, stage=stage, request=body, actor_id=user_id
        )
    )


async def adopt_candidate(
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    body: CandidateAdoptRequest,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
):
    result = await CandidateAdoptionApplication(service).adopt(
        requirement_id=requirement_id, kind=kind, stage=stage, request=body, actor_id=user_id
    )
    return success_payload(asdict(result))


async def preview_ui_import(
    requirement_id: str,
    body: CurrentImportPreviewRequest,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
    settings: Settings = Depends(get_settings),
) -> dict:
    return await preview_current_import(
        requirement_id, "ui", "ui_yaml", body, user_id, service, settings
    )


async def preview_current_import(
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    body: CurrentImportPreviewRequest,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
    settings: Settings = Depends(get_settings),
):
    result = await CurrentImportApplication(service, secret=settings.jwt_key).preview(
        requirement_id=requirement_id,
        kind=kind,
        stage=stage,
        current_token=body.expected_current_token,
        target_id=body.target_id,
        perf_files=body.perf_files,
        selected_function_keys=body.selected_function_keys,
        selected_case_names=body.selected_case_names,
        append_to_suite_id=body.append_to_suite_id,
        actor_id=user_id,
    )
    return success_payload(asdict(result))


async def import_current_stage(
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    body: CurrentImportRequest,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
    settings: Settings = Depends(get_settings),
):
    return success_payload(
        await CurrentImportApplication(service, secret=settings.jwt_key).execute(
            requirement_id=requirement_id,
            kind=kind,
            stage=stage,
            request=body,
            actor_id=user_id,
        )
    )


async def import_ui_surface_elements(
    requirement_id: str,
    body: UiSurfaceElementImportRequest,
    user_id: str = Depends(get_current_user_id),
    service: GenerationChainService = Depends(get_generation_chain),
    elements: UiElementService = Depends(get_ui_element_service),
):
    result = await UiSurfaceElementImport(service, elements).run(
        requirement_id=requirement_id, request=body, actor_id=user_id
    )
    return success_payload(result.model_dump(by_alias=True))
