from typing import Annotated

from fastapi import Depends, Header, Query, Request, Response

from testing_agent.api.deps_agent import get_agent_access
from testing_agent.api.deps_auth import get_current_user_id
from testing_agent.api.deps_generation import get_generation_chain
from testing_agent.api.deps_projects import get_requirement_service
from testing_agent.core.errors import ErrBadRequest, success_payload
from testing_agent.schemas.agent import Approve, Deny, Device, Exchange, Inspect, Pat
from testing_agent.schemas.agent_creation import CreateRequest, PreviewRequest
from testing_agent.schemas.agent_generation import Cancel, ExternalSubmission, Run
from testing_agent.schemas.agent_review import Record
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.agent_access import AgentAccess
from testing_agent.services.agent_creation import AgentCreation
from testing_agent.services.agent_external_generation import ExternalGeneration
from testing_agent.services.agent_platform_generation import AgentPlatformGeneration
from testing_agent.services.agent_queries import AgentQueries
from testing_agent.services.agent_review import AgentReview
from testing_agent.services.generation_chain import GenerationChainService
from testing_agent.services.requirement import RequirementService

Access = Annotated[AgentAccess, Depends(get_agent_access)]
UserId = Annotated[str, Depends(get_current_user_id)]
Bearer = Annotated[str, Header(alias="Authorization")]
Page = Annotated[int, Query(ge=1)]


def no_cache(response: Response, request: Request):
    response.headers["Cache-Control"] = "no-store"
    allowed = (
        {"page", "pageSize", "invalidated", "requirementId"}
        if request.url.path.endswith("/function-test-cases")
        else {"regenerate"}
        if request.scope["endpoint"] is plan
        else {"page", "pageSize"}
        if request.url.path.endswith(("/requirements", "/candidates"))
        else {"page"}
        if request.url.path.endswith(("/grants", "/audit"))
        else set()
    )
    if set(request.query_params) - allowed or len(request.query_params.multi_items()) != len(
        request.query_params
    ):
        raise ErrBadRequest()


async def start(body: Device, request: Request, service: Access):
    return success_payload(
        await service.start(body, request.client.host if request.client else "unknown")
    )


async def inspect(body: Inspect, uid: UserId, service: Access):
    return success_payload(await service.inspect(uid, body.user_code))


async def decide(body: Approve | Deny, uid: UserId, service: Access):
    return success_payload(await service.decide(uid, body))


async def exchange(body: Exchange, service: Access):
    return success_payload(await service.exchange(body.device_code))


async def pat(body: Pat, uid: UserId, service: Access):
    return success_payload(await service.pat(uid, body))


async def grants(uid: UserId, service: Access, page: Page = 1):
    return success_payload(await service.history(uid, page, False))


async def audit(uid: UserId, service: Access, page: Page = 1):
    return success_payload(await service.history(uid, page, True))


async def revoke(grant_id: str, uid: UserId, service: Access):
    return success_payload(await service.revoke(uid, grant_id))


async def revoke_self(authorization: Bearer, service: Access):
    grant = await service.authenticate(authorization)
    return success_payload(await service.revoke(grant.user_id, grant.grant_id))


async def profile(authorization: Bearer, service: Access):
    return success_payload(await AgentQueries(service).read(authorization, "auth.whoami"))


async def projects(authorization: Bearer, service: Access):
    return success_payload(await AgentQueries(service).read(authorization, "project.list"))


async def sprints(project_id: str, authorization: Bearer, service: Access):
    return success_payload(
        await AgentQueries(service).read(authorization, "sprint.list", project=project_id)
    )


async def requirements(
    sprint_id: str,
    authorization: Bearer,
    service: Access,
    page: Page = 1,
    page_size: int = Query(20, alias="pageSize", ge=1, le=100),
):
    return success_payload(
        await AgentQueries(service).read(
            authorization, "requirement.list", sprint=sprint_id, page=page, size=page_size
        )
    )


async def requirement(requirement_id: str, authorization: Bearer, service: Access):
    return success_payload(
        await AgentQueries(service).read(
            authorization, "requirement.get", requirement=requirement_id
        )
    )


async def cases(
    project_id: str,
    authorization: Bearer,
    service: Access,
    page: Page = 1,
    page_size: int = Query(20, alias="pageSize", ge=1, le=200),
    requirement_id: str = Query("", alias="requirementId"),
    invalidated: bool | None = None,
):
    return success_payload(
        await AgentQueries(service).read(
            authorization,
            "case.list",
            project=project_id,
            page=page,
            size=page_size,
            requirement=requirement_id,
            invalidated=invalidated,
        )
    )


async def case(case_id: str, authorization: Bearer, service: Access):
    return success_payload(
        await AgentQueries(service).read(authorization, "case.get", case=case_id)
    )


Chain = Annotated[GenerationChainService, Depends(get_generation_chain)]


async def graph(requirement_id: str, authorization: Bearer, service: Access, chain: Chain):
    return success_payload(
        await AgentQueries(service).read(
            authorization, "generation.graph", chain=chain, requirement=requirement_id
        )
    )


async def stage_status(
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    authorization: Bearer,
    service: Access,
    chain: Chain,
):
    return success_payload(
        await AgentQueries(service).read(
            authorization,
            "generation.status",
            chain=chain,
            requirement=requirement_id,
            kind=kind,
            stage=stage,
        )
    )


async def candidates(
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    authorization: Bearer,
    service: Access,
    chain: Chain,
    page: Page = 1,
    page_size: int = Query(20, alias="pageSize", ge=1, le=100),
):
    return success_payload(
        await AgentQueries(service).read(
            authorization,
            "candidate.list",
            chain=chain,
            requirement=requirement_id,
            kind=kind,
            stage=stage,
            page=page,
            size=page_size,
        )
    )


async def candidate(
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    candidate_id: str,
    authorization: Bearer,
    service: Access,
    chain: Chain,
):
    return success_payload(
        await AgentQueries(service).read(
            authorization,
            "candidate.get",
            chain=chain,
            requirement=requirement_id,
            kind=kind,
            stage=stage,
            candidate=candidate_id,
        )
    )


async def models(project_id: str, authorization: Bearer, service: Access, chain: Chain):
    return success_payload(
        await AgentPlatformGeneration(service, chain).models(authorization, project_id)
    )


async def run(
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    body: Run,
    authorization: Bearer,
    service: Access,
    chain: Chain,
):
    return success_payload(
        await AgentPlatformGeneration(service, chain).run(
            authorization, requirement_id, kind, stage, body
        )
    )


async def progress(attempt_id: str, authorization: Bearer, service: Access, chain: Chain):
    return success_payload(
        await AgentPlatformGeneration(service, chain).progress(authorization, attempt_id)
    )


async def cancel(
    attempt_id: str, body: Cancel, authorization: Bearer, service: Access, chain: Chain
):
    return success_payload(
        await AgentPlatformGeneration(service, chain).progress(
            authorization, attempt_id, cancel=True
        )
    )


async def prepare_external(
    requirement_id: str, stage: str, authorization: Bearer, service: Access, chain: Chain
):
    return success_payload(
        await ExternalGeneration(service, chain).execute(authorization, requirement_id, stage)
    )


async def submit_external(
    requirement_id: str,
    stage: str,
    body: ExternalSubmission,
    authorization: Bearer,
    service: Access,
    chain: Chain,
):
    return success_payload(
        await ExternalGeneration(service, chain).execute(authorization, requirement_id, stage, body)
    )


async def review_get(
    requirement_id: str,
    stage: str,
    candidate_id: str,
    snapshot_id: str,
    authorization: Bearer,
    service: Access,
    chain: Chain,
):
    return success_payload(
        await AgentReview(service, chain).review(
            authorization, requirement_id, stage, candidate_id, snapshot_id
        )
    )


async def review_record(
    requirement_id: str,
    stage: str,
    candidate_id: str,
    snapshot_id: str,
    body: Record,
    authorization: Bearer,
    service: Access,
    chain: Chain,
):
    return success_payload(
        await AgentReview(service, chain).review(
            authorization, requirement_id, stage, candidate_id, snapshot_id, body
        )
    )


async def review_prepare(
    requirement_id: str,
    stage: str,
    candidate_id: str,
    snapshot_id: str,
    authorization: Bearer,
    service: Access,
    chain: Chain,
):
    return success_payload(
        await ExternalGeneration(service, chain).execute(
            authorization, requirement_id, stage, revision=(candidate_id, snapshot_id)
        )
    )


async def review_submit(
    requirement_id: str,
    stage: str,
    candidate_id: str,
    snapshot_id: str,
    body: ExternalSubmission,
    authorization: Bearer,
    service: Access,
    chain: Chain,
):
    return success_payload(
        await ExternalGeneration(service, chain).execute(
            authorization, requirement_id, stage, body, revision=(candidate_id, snapshot_id)
        )
    )


async def plan(
    requirement_id: str,
    goal: str,
    authorization: Bearer,
    service: Access,
    chain: Chain,
    regenerate: bool = False,
):
    return success_payload(
        await AgentQueries(service).read(
            authorization,
            "generation.plan",
            chain=chain,
            requirement=requirement_id,
            goal=goal,
            regenerate=regenerate,
        )
    )


Requirements = Annotated[RequirementService, Depends(get_requirement_service)]


async def preview_sprint(
    project_id: str,
    body: PreviewRequest,
    authorization: Bearer,
    service: Access,
    requirements: Requirements,
):
    return success_payload(
        await AgentCreation(service, requirements).execute(
            authorization, "sprint", project_id, body
        )
    )


async def create_sprint(
    project_id: str,
    body: CreateRequest,
    authorization: Bearer,
    service: Access,
    requirements: Requirements,
):
    return success_payload(
        await AgentCreation(service, requirements).execute(
            authorization, "sprint", project_id, body
        )
    )


async def preview_requirement(
    sprint_id: str,
    body: PreviewRequest,
    authorization: Bearer,
    service: Access,
    requirements: Requirements,
):
    return success_payload(
        await AgentCreation(service, requirements).execute(
            authorization, "requirement", sprint_id, body
        )
    )


async def create_requirement(
    sprint_id: str,
    body: CreateRequest,
    authorization: Bearer,
    service: Access,
    requirements: Requirements,
):
    return success_payload(
        await AgentCreation(service, requirements).execute(
            authorization, "requirement", sprint_id, body
        )
    )
