from testing_agent.core.errors import AppError, ErrNotFound, ErrUnauthorized
from testing_agent.domain.function_case_query import FunctionCaseQuery
from testing_agent.repositories.function_test_case import FunctionTestCaseRepository
from testing_agent.repositories.requirement import RequirementRepository
from testing_agent.repositories.sprint import SprintRepository
from testing_agent.schemas.function_test_case import FunctionCaseResponse
from testing_agent.services.agent_access import AgentAccess, now
from testing_agent.services.agent_generation import AgentGeneration
from testing_agent.services.agent_goal_plan import goal_plan
from testing_agent.services.common import dump, list_payload
from testing_agent.services.function_test_case import FunctionTestCaseService
from testing_agent.services.requirement import RequirementService, dump_requirement
from testing_agent.services.sprint import SprintService


class AgentQueries:
    def __init__(self, access: AgentAccess):
        self.access = access
        session = access.repo.session
        self.sprints = SprintService(SprintRepository(session), access.projects)
        self.requirements = RequirementService(RequirementRepository(session), self.sprints)
        self.cases = FunctionTestCaseService(FunctionTestCaseRepository(session))

    async def read(self, header: str, command: str, **args):
        self.access.enabled()
        grant = await self.access.authenticate(header)
        uid, gid = grant.user_id, grant.grant_id
        repo = self.access.repo
        pairs = {(a.project_id, a.operation) for a in await repo.actions([gid])}
        try:
            result = await self._resolve(uid, pairs, command, **args)
        except AppError as err:
            await repo.rollback()
            repo.event(uid, command, gid, err.code)
            await repo.commit()
            if err.http_code in (403, 404):
                raise ErrNotFound() from err
            raise
        grant.last_used_at = now()
        repo.event(uid, command, gid)
        await repo.commit()
        return result

    async def _resolve(
        self,
        uid,
        pairs,
        command,
        *,
        project="",
        sprint="",
        requirement="",
        case="",
        page=1,
        size=20,
        invalidated=None,
        chain=None,
        kind=None,
        stage=None,
        candidate=None,
        goal=None,
        regenerate=False,
    ):
        def check(pid, op):
            if (pid, op) not in pairs:
                raise ErrNotFound()

        if chain is not None:
            req = await self.requirements.get_accessible_entity(uid, requirement)
            parent = await self.sprints.get_accessible_entity(uid, req.sprint_id)
            check(
                parent.project_id,
                "candidate:read" if command == "candidate.get" else "generation:read",
            )
            if command == "generation.plan":
                return await goal_plan(
                    chain,
                    requirement,
                    uid,
                    goal,
                    regenerate,
                    has_document=bool(req.document_file_id and req.document_hash),
                )
            generation = AgentGeneration(chain, requirement)
            if command == "generation.graph":
                return await generation.graph(uid)
            if command == "generation.status":
                return await generation.status(uid, kind, stage)
            if command == "candidate.list":
                return await generation.candidates(uid, kind, stage, page, size)
            if command == "candidate.get":
                return await generation.detail(uid, kind, stage, candidate)
            raise ErrUnauthorized()
        if command == "auth.whoami":
            return dict(userId=uid, name=(await self.access.account(uid)).nickname)
        if command == "project.list":
            projects = await self.access.repo.visible_projects(
                await self.access.account(uid), {pid for pid, op in pairs if op == "project:read"}
            )
            return list_payload([dict(projectId=p.project_id, name=p.name) for p in projects])
        if command == "sprint.list":
            check(project, "sprint:read")
            return await self.sprints.list(uid, project)
        if command == "requirement.list":
            parent = await self.sprints.get_accessible_entity(uid, sprint)
            check(parent.project_id, "requirement:read")
            return await self.requirements.list(uid, sprint, page, size)
        if command == "requirement.get":
            req = await self.requirements.get_accessible_entity(uid, requirement)
            parent = await self.sprints.get_accessible_entity(uid, req.sprint_id)
            check(parent.project_id, "requirement:read")
            return dump_requirement(req)
        if command == "case.list":
            check(project, "case:read")
            if requirement:
                _, _, owner = await self.cases.access.get_accessible_requirement_context(
                    uid, requirement
                )
                if owner.project_id != project:
                    raise ErrNotFound()
            query = FunctionCaseQuery.for_page(
                project,
                page=page,
                page_size=size,
                requirement_id=requirement,
                invalidated=invalidated,
            )
            return await self.cases.list_project_cases(uid, query)
        if command == "case.get":
            item = await self.cases.access.get_accessible_entity(uid, case)
            *_, owner = await self.cases.access.get_accessible_suite_context(uid, item.suite_id)
            check(owner.project_id, "case:read")
            return dump(FunctionCaseResponse, item)
        raise ErrUnauthorized()
