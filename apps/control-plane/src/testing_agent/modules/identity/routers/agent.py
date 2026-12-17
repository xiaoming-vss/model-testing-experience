from fastapi import APIRouter, Depends

from testing_agent.modules.identity.handlers import agent
from testing_agent.schemas import agent as dto
from testing_agent.schemas import agent_creation as creation
from testing_agent.schemas import agent_generation as gen
from testing_agent.schemas.agent_review import CheckView
from testing_agent.schemas.common import ApiResponse, ListResponse

router = APIRouter(dependencies=[Depends(agent.no_cache)])
router.post("/agent-auth/device", response_model=ApiResponse[dto.DeviceStarted])(agent.start)
router.post("/agent-auth/exchange", response_model=ApiResponse[dto.Pending | dto.Issued])(
    agent.exchange
)
router.post("/agent-hub/device/inspect", response_model=ApiResponse[dto.DeviceInfo])(agent.inspect)
router.post("/agent-hub/device/decision", response_model=ApiResponse[dto.Decision])(agent.decide)
router.post("/agent-hub/pats", response_model=ApiResponse[dto.PatIssued])(agent.pat)
router.get("/agent-hub/grants", response_model=ApiResponse[dto.Grants])(agent.grants)
router.get("/agent-hub/audit", response_model=ApiResponse[dto.History])(agent.audit)
router.post("/agent-hub/grants/{grant_id}/revoke", response_model=ApiResponse[dto.Revoked])(
    agent.revoke
)
router.post("/agent/session/revoke", response_model=ApiResponse[dto.Revoked])(agent.revoke_self)
router.get("/agent/user", response_model=ApiResponse[dto.Profile])(agent.profile)
router.get("/agent/projects", response_model=ApiResponse[ListResponse[dto.ProjectItem]])(
    agent.projects
)
router.get(
    "/agent/projects/{project_id}/sprints", response_model=ApiResponse[ListResponse[dto.SprintItem]]
)(agent.sprints)
router.get(
    "/agent/sprints/{sprint_id}/requirements",
    response_model=ApiResponse[ListResponse[dto.RequirementItem]],
)(agent.requirements)
router.get(
    "/agent/requirements/{requirement_id}", response_model=ApiResponse[dto.RequirementDetail]
)(agent.requirement)
router.get(
    "/agent/projects/{project_id}/function-test-cases",
    response_model=ApiResponse[ListResponse[dto.CaseItem]],
)(agent.cases)
router.get("/agent/function-test-cases/{case_id}", response_model=ApiResponse[dto.CaseDetail])(
    agent.case
)

_graph = "/agent/requirements/{requirement_id}/generation"
_stage = _graph + "/{kind}/stages/{stage}"
router.get(_graph + "/plans/{goal}", response_model=ApiResponse[gen.GoalPlan])(agent.plan)
router.get(_graph, response_model=ApiResponse[gen.Graph])(agent.graph)
router.get(_stage, response_model=ApiResponse[gen.Status])(agent.stage_status)
router.get(_stage + "/candidates", response_model=ApiResponse[ListResponse[gen.Summary]])(
    agent.candidates
)
router.get(_stage + "/candidates/{candidate_id}", response_model=ApiResponse[gen.Detail])(
    agent.candidate
)

_run = "/agent/generation/runs/{attempt_id}"
router.get(
    "/agent/projects/{project_id}/generation/models",
    response_model=ApiResponse[ListResponse[gen.ModelItem]],
)(agent.models)
router.post(_stage + "/runs", response_model=ApiResponse[gen.Receipt])(agent.run)
router.get(_run, response_model=ApiResponse[gen.Progress])(agent.progress)
router.post(_run + "/cancel", response_model=ApiResponse[gen.Progress])(agent.cancel)

_external = _graph + "/function/stages/{stage}/external"
router.get(_external, response_model=ApiResponse[gen.ExternalPacket])(agent.prepare_external)
router.post(_external, response_model=ApiResponse[gen.ExternalReceipt])(agent.submit_external)

_review = (
    _graph + "/function/stages/{stage}/candidates/{candidate_id}/snapshots/{snapshot_id}/review"
)
router.get(_review, response_model=ApiResponse[CheckView])(agent.review_get)
router.post(_review, response_model=ApiResponse[CheckView])(agent.review_record)
router.get(_review + "/revision", response_model=ApiResponse[gen.ExternalPacket])(
    agent.review_prepare
)
router.post(_review + "/revision", response_model=ApiResponse[gen.ExternalReceipt])(
    agent.review_submit
)

_sprints = "/agent/projects/{project_id}/sprints"
_requirements = "/agent/sprints/{sprint_id}/requirements"
router.post(_sprints + "/preview", response_model=ApiResponse[creation.CreationPreview])(
    agent.preview_sprint
)
router.post(_sprints, response_model=ApiResponse[creation.SprintCreated])(agent.create_sprint)
router.post(_requirements + "/preview", response_model=ApiResponse[creation.CreationPreview])(
    agent.preview_requirement
)
router.post(_requirements, response_model=ApiResponse[creation.RequirementCreated])(
    agent.create_requirement
)
