"""Read one functional goal without scheduling or changing any stage."""

from typing import cast

from testing_agent.core.errors import ErrBadRequest
from testing_agent.domain.generation_chain import (
    kind_for_stage,
    optional_upstream_stages,
    upstream_stages,
)
from testing_agent.repositories.generation_candidate_view import CandidateStageStatus
from testing_agent.schemas.agent_generation import GoalPlan, PlanStep
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.generation_chain import GenerationChainService


async def goal_plan(
    chain: GenerationChainService,
    rid: str,
    uid: str,
    goal: str,
    regenerate: bool,
    *,
    has_document: bool,
) -> GoalPlan:
    if goal not in {"requirement_analysis", "case_names", "detailed_cases"}:
        raise ErrBadRequest()
    rows: dict[str, CandidateStageStatus] = {}
    loaded: set[str] = set()
    steps: dict[str, PlanStep] = {}
    visiting: set[str] = set()

    async def visit(stage: str) -> None:
        if stage in steps:
            return
        kind = cast(DesignKind, kind_for_stage(stage))
        if stage in visiting or kind not in {"function", "requirement_analysis"}:
            raise ErrBadRequest()
        visiting.add(stage)
        if kind not in loaded:
            statuses = await chain.candidate_statuses(rid, kind, uid)
            rows.update((row.stage, row) for row in statuses)
            loaded.add(kind)
        row = rows.get(stage)
        step = PlanStep(
            kind=kind,
            stage=stage,
            action="generate",
            current_candidate_id=row.current_candidate_id if row else None,
            active_attempt_id=row.active_attempt_id if row else None,
            available_count=row.candidate_count if row else 0,
            optional_stages=list(optional_upstream_stages(kind, stage)),
        )
        if not row:
            step.action = "configure"
        elif row.active_attempt_id:
            step.action = "wait"
        elif not (stage == goal and regenerate):
            if row.current_candidate_id:
                step.action = "invalid" if row.invalidated_at else "reuse"
            elif row.candidate_count:
                step.action = "inspect"
            elif row.last_status in {"failed", "error", "canceled"}:
                step.action = "failed"
        if step.action == "generate" and stage == "extracting_text" and not has_document:
            step.action = "missing_document"
        if step.action == "generate":
            for source in upstream_stages(kind, stage):
                await visit(source)
                if steps[source].action != "reuse":
                    step.action = "blocked"
        visiting.remove(stage)
        steps[stage] = step

    await visit(goal)
    next_stage = next((s.stage for s in steps.values() if s.action != "reuse"), None)
    return GoalPlan(
        requirement_id=rid,
        goal=goal,
        regenerate=regenerate,
        next_stage=next_stage,
        steps=list(steps.values()),
    )
