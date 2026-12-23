from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.domain.ui_coverage import review_reason
from testing_agent.models import FunctionTestCase, UiCaseFunctionLink, UiTestCase


def coverage_fields(link: UiCaseFunctionLink, case: FunctionTestCase) -> dict[str, Any]:
    reason = review_reason(case, link.synced_function_hash)
    return dict(
        link_id=link.link_id,
        ui_case_id=link.ui_case_id,
        coverage=link.coverage,
        source=link.source,
        limitations=link.limitations,
        needs_review=bool(reason),
        review_reason=reason,
    )


async def function_coverage(
    session: AsyncSession, cases: Sequence[FunctionTestCase]
) -> dict[str, dict[str, Any]]:
    by_id = {case.case_id: case for case in cases}
    result: dict[str, dict[str, Any]] = {key: {"status": "none", "links": []} for key in by_id}
    if not cases:
        return result
    rows = await session.execute(
        select(UiCaseFunctionLink, UiTestCase.name, UiTestCase.invalidated_at)
        .join(UiTestCase, UiTestCase.case_id == UiCaseFunctionLink.ui_case_id)
        .where(UiCaseFunctionLink.function_case_id.in_(list(by_id)))
        .order_by(UiCaseFunctionLink.id)
    )
    for link, name, invalid in rows:
        data = result[link.function_case_id]
        if data["status"] != "full":
            data["status"] = link.coverage
        data["links"].append(
            dict(
                **coverage_fields(link, by_id[link.function_case_id]),
                ui_case_name=name,
                ui_case_invalidated=invalid is not None,
            )
        )
    return result


def coverage_conditions(status: str) -> list[Any]:
    links = select(UiCaseFunctionLink.id).where(
        UiCaseFunctionLink.function_case_id == FunctionTestCase.case_id
    )
    full = links.where(UiCaseFunctionLink.coverage == "full").exists()
    options: dict[str, list[Any]] = {
        "full": [full],
        "partial": [links.exists(), ~full],
        "none": [~links.exists()],
    }
    return options.get(status, [])
