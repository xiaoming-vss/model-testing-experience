"""Read-only profile hints, scoped to currently bound platform repositories."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.domain.repository_profile import parse_repository_profile
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    AiGenerationStageContent,
    RequirementGenerationChain,
)
from testing_agent.models.requirement_software_repository import RequirementSoftwareRepository
from testing_agent.models.software_repository import SoftwareRepository
from testing_agent.schemas.api_interface_config import (
    ConfigProfileContext,
    ConfigProfileRepositoryRef,
)


async def read_config_profile_context(
    session: AsyncSession, requirement_id: str, project_id: str
) -> ConfigProfileContext:
    """Return safe display hints without document access or provenance validation."""
    row = (
        await session.execute(
            select(AiGenerationStageContent, AiGenerationCandidate)
            .join(
                RequirementGenerationChain,
                RequirementGenerationChain.chain_id == AiGenerationStageContent.chain_id,
            )
            .outerjoin(
                AiGenerationCandidate,
                (AiGenerationCandidate.candidate_id == AiGenerationStageContent.source_candidate_id)
                & (AiGenerationCandidate.chain_id == AiGenerationStageContent.chain_id)
                & (AiGenerationCandidate.stage_id == AiGenerationStageContent.stage_id),
            )
            .where(
                RequirementGenerationChain.requirement_id == requirement_id,
                RequirementGenerationChain.kind == "repository_profile",
                AiGenerationStageContent.stage == "generate",
            )
        )
    ).one_or_none()
    empty = ConfigProfileContext(has_adopted_profile=False)
    if row is None or not row[0].source_candidate_id:
        return empty
    slot, candidate = row
    if slot.invalidated_at is not None:
        return ConfigProfileContext(
            has_adopted_profile=False,
            profile_candidate_id=slot.source_candidate_id,
            invalidated=True,
        )
    profile = parse_repository_profile(candidate.content) if candidate else None
    if profile is None:
        return empty
    repositories = (
        await session.scalars(
            select(SoftwareRepository)
            .join(
                RequirementSoftwareRepository,
                RequirementSoftwareRepository.software_repository_id
                == SoftwareRepository.software_repository_id,
            )
            .where(
                RequirementSoftwareRepository.requirement_id == requirement_id,
                SoftwareRepository.project_id == project_id,
            )
        )
    ).all()
    refs = []
    seen = set()
    for item in profile["repositories"]:
        role = item["role"]
        if role not in {"backend", "fullstack"}:
            continue
        for repo in repositories:
            if (
                repo.repository_project_id != item["repositoryId"]
                or repo.repository_path != item["pathWithNamespace"]
                or repo.software_repository_id in seen
            ):
                continue
            seen.add(repo.software_repository_id)
            refs.append(
                ConfigProfileRepositoryRef(
                    software_repository_id=repo.software_repository_id,
                    name=repo.name or repo.repository_path,
                    role=role,
                )
            )
    return ConfigProfileContext(
        has_adopted_profile=True,
        profile_candidate_id=candidate.candidate_id,
        backend_repositories=refs,
    )
