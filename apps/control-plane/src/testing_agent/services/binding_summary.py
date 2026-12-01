"""Load display-only code repository bindings for an already authorized resource list."""

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.repositories.requirement_software_repository import (
    RequirementSoftwareRepositoryRepository,
)


async def load_code_binding_summaries(
    session: AsyncSession, resource_ids: Sequence[str]
) -> dict[str, list[dict[str, str]]]:
    rows = await RequirementSoftwareRepositoryRepository(session).list_code_summaries(resource_ids)
    summaries: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        summaries.setdefault(str(row["requirement_id"]), []).append(
            {
                "repository": str(row["repository"]),
                "branch": str(row["branch"] or ""),
                "baseline_branch": str(row["baseline_branch"] or ""),
            }
        )
    return summaries
