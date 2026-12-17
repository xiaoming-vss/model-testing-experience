from testing_agent.repositories.agent_reviews import AgentReviews
from testing_agent.schemas.agent_review import CheckView


def view(candidate, check) -> CheckView:
    external = (candidate.source_snapshot_json or {}).get("external") or {}
    depth = external.get("round", 0)
    report = check.report["data"] if check else {}
    questions = report.get("questions", [])
    answers = [a["data"] for a in check.answers] if check else []
    answered = {a["id"] for a in answers}
    pending = [q for q in questions if q["id"] not in answered]
    state = "user_decision"
    if not check:
        state = "unchecked"
    elif check.child_id:
        state = "revised"
    elif any(q["critical"] for q in pending):
        state = "ask_user"
    elif pending:
        state = "investigate"
    elif any(q["route"] != "current" for q in questions):
        state = "upstream"
    elif depth >= 3:
        state = "limit"
    elif report.get("suggestion"):
        state = "ready"
    return CheckView.model_validate(
        dict(
            candidate_id=candidate.candidate_id,
            snapshot_id=candidate.snapshot_id,
            round=depth,
            state=state,
            summary=report.get("summary"),
            suggestion=report.get("suggestion"),
            questions=questions,
            answers=answers,
            parent_id=external.get("parentId"),
            child_id=check.child_id if check else None,
        )
    )


async def browser_check(session, candidate):
    repo = AgentReviews(session)
    if not await repo.installed():
        return None
    check = await repo.check(candidate)
    if check or (candidate.source_snapshot_json or {}).get("external", {}).get("round"):
        return view(candidate, check)
    return None
