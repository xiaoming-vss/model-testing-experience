"""One self-check per candidate snapshot. Answers are append-only."""

from pydantic import ValidationError

from testing_agent.core.errors import AppError, ErrBadRequest, ErrNotFound
from testing_agent.models.agent import AgentCandidateCheck
from testing_agent.repositories.agent_reviews import AgentReviews
from testing_agent.repositories.generation_candidate_storage import candidate_stage_scope
from testing_agent.schemas.agent_review import Answers, Record, Report
from testing_agent.services.agent_access import now
from testing_agent.services.agent_external_rules import RULES
from testing_agent.services.agent_platform_generation import (
    AgentGenerationAccess,
    ExternalInputError,
)
from testing_agent.services.agent_review_view import view
from testing_agent.services.generation_application_scope import GenerationApplicationScope
from testing_agent.services.generation_artifact_validation import strict_json_object


def record(candidate, check, body: Record, grant):
    try:
        raw = strict_json_object(body.content)
        item = Answers.model_validate(raw) if "answers" in raw else Report.model_validate(raw)
    except (AppError, ValidationError, RecursionError) as exc:
        raise ExternalInputError(400, "invalid_review", 400) from exc

    def entry(data):
        return dict(userId=grant.user_id, grantId=grant.grant_id, at=now().isoformat(), data=data)

    if isinstance(item, Report):
        if len({q.id for q in item.questions}) != len(item.questions) or len(
            {q.question.casefold() for q in item.questions}
        ) != len(item.questions):
            raise ExternalInputError(400, "duplicate_question", 400)
        data = item.model_dump()
        if check:
            if check.report["data"] != data:
                raise ExternalInputError(409, "check_exists", 409)
            return check
        return AgentCandidateCheck(
            candidate_id=candidate.candidate_id,
            snapshot_id=candidate.snapshot_id,
            report=entry(data),
            answers=[],
        )
    if not check:
        raise ExternalInputError(409, "check_required", 409)
    questions = {q["id"]: q for q in check.report["data"]["questions"]}
    existing = {a["data"]["id"]: a["data"] for a in check.answers}
    if len({a.id for a in item.answers}) != len(item.answers):
        raise ExternalInputError(400, "duplicate_question", 400)
    for answer in item.answers:
        question = questions.get(answer.id)
        if not question:
            raise ExternalInputError(400, "unknown_question", 400)
        if question["critical"] and answer.source != "user_relay":
            raise ExternalInputError(409, "ask_user", 409)
        data = answer.model_dump()
        if answer.id in existing:
            if existing[answer.id] != data:
                raise ExternalInputError(409, "answer_exists", 409)
        else:
            check.answers = [*check.answers, entry(data)]
    return check


class AgentReview(AgentGenerationAccess):
    async def review(
        self,
        header: str,
        rid: str,
        stage: str,
        candidate_id: str,
        snapshot_id: str,
        body: Record | None = None,
    ):
        command = "review.record" if body else "review.get"
        async with self.authorized(header, command) as grant:
            if stage not in RULES:
                raise ErrBadRequest()
            uid, gid = grant.user_id, grant.grant_id
            parent = await self.functional_permissions(
                uid, gid, rid, stage, review=True, generate=False
            )
            scope = GenerationApplicationScope(self.chain, action="execute")
            await scope.lock_parents(rid, uid, parent)
            session = self.repo.session
            target = await candidate_stage_scope(
                session, requirement_id=rid, kind="function", stage=stage
            )
            if not target:
                raise ErrNotFound()
            repo = AgentReviews(session)
            candidate = await repo.candidate(target[0], target[1], candidate_id, snapshot_id)
            check = await repo.check(candidate, lock=True)
            if body:
                check = record(candidate, check, body, grant)
                repo.add(check)
            result = view(candidate, check)
            self.audit(grant, command)
            await repo.commit()
            return result
