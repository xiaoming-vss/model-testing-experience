"""Read historical targets and durable review results within the authorized project."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.models.ai_generate_import import AiGenerateImport
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.function_test_suite import FunctionTestSuite
from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint import Sprint


async def lock_history_cases(
    session: AsyncSession, project_id: str, case_ids: set[str]
) -> dict[str, tuple[FunctionTestCase, str]]:
    if not case_ids:
        return {}
    rows = await session.execute(
        select(FunctionTestCase, FunctionTestSuite.requirement_id)
        .join(FunctionTestSuite, FunctionTestCase.suite_id == FunctionTestSuite.suite_id)
        .join(Requirement, Requirement.requirement_id == FunctionTestSuite.requirement_id)
        .join(Sprint, Sprint.sprint_id == Requirement.sprint_id)
        .where(FunctionTestCase.case_id.in_(case_ids), Sprint.project_id == project_id)
        .order_by(FunctionTestCase.suite_id, FunctionTestCase.case_id)
        .execution_options(populate_existing=True)
        .with_for_update()
    )
    return {case.case_id: (case, rid) for case, rid in rows}


async def imported_review(
    session: AsyncSession, requirement_id: str, candidate_id: str | None
) -> dict | None:
    if not candidate_id:
        return None
    result = await session.scalar(
        select(AiGenerateImport.source_snapshot_json)
        .where(
            AiGenerateImport.requirement_id == requirement_id,
            AiGenerateImport.kind == "function",
            AiGenerateImport.source_candidate_id == candidate_id,
        )
        .order_by(AiGenerateImport.imported_at.desc())
        .limit(1)
    )
    return (result or {}).get("functionReview")
