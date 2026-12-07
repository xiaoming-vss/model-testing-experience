"""Scoped, bounded reads for automatic API interface matching."""

import json
import logging
from itertools import batched, islice
from typing import Any

from sqlalchemy import and_, select, tuple_
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.domain.api_dependency_graph import pointer_text, request_fields, response_fields
from testing_agent.domain.api_interface import normalize_path, path_key
from testing_agent.domain.api_interface_match import digest
from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.api_interface import ApiInterface
from testing_agent.models.api_interface_match import (
    ApiInterfaceMatchConfirmation,
    ApiInterfaceMatchRun,
)
from testing_agent.models.generation_candidates import AiGenerationCandidate
from testing_agent.models.requirement_software_repository import RequirementSoftwareRepository
from testing_agent.models.software_repository import SoftwareRepository
from testing_agent.repositories.api_generation_snapshot import project_api_generation_snapshot

logger = logging.getLogger(__name__)
CATALOG_PAGE = 100
CATALOG_REPOSITORY_LIMIT = 1000
CATALOG_BYTE_LIMIT = 1_500_000


async def read_extraction_attempt(
    session: AsyncSession,
    *,
    requirement_id: str,
    chain_id: str,
    stage_id: str,
    attempt_id: str | None = None,
    confirmation_id: str | None = None,
) -> dict[str, Any] | None:
    """Project an authorized extraction attempt without worker messages or snapshots."""
    attempt = AiGenerationAttempt
    candidate = AiGenerationCandidate
    confirmation = ApiInterfaceMatchConfirmation
    run = ApiInterfaceMatchRun
    source_id = attempt.input_snapshot_json["source"]["apiMatchContext"][
        "confirmationId"
    ].as_string()
    query = (
        select(
            attempt.id,
            attempt.status,
            candidate.candidate_id,
            run.run_id,
            confirmation.confirmation_id,
            attempt.input_snapshot_json["source"]["apiInterfaceConfigRef"],
        )
        .select_from(attempt)
        .outerjoin(
            candidate,
            and_(
                candidate.stage_id == attempt.stage_id,
                candidate.chain_id == chain_id,
                candidate.current_attempt_id == attempt.id,
                candidate.disposition != "deleted",
            ),
        )
        .outerjoin(confirmation, confirmation.confirmation_id == source_id)
        .outerjoin(
            run, and_(run.run_id == confirmation.run_id, run.requirement_id == requirement_id)
        )
        .where(attempt.stage_id == stage_id)
    )
    if attempt_id is not None:
        query = query.where(attempt.id == attempt_id)
    elif confirmation_id is not None:
        query = query.where(
            run.run_id.is_not(None), confirmation.confirmation_id == confirmation_id
        )
    else:
        raise ValueError("attempt or confirmation identity required")
    row = (await session.execute(query.order_by(attempt.attempt_no.desc()).limit(1))).one_or_none()
    if row is None:
        return None
    identifier, status, candidate_id, match_run_id, match_confirmation_id, config_ref = row
    message = {
        "failed": "接口提取失败，请重试",
        "error": "接口提取失败，请重试",
        "canceled": "接口提取已取消",
    }.get(status, "")
    return {
        "attemptId": identifier,
        "status": status,
        "candidateId": candidate_id,
        "confirmationId": match_confirmation_id if match_run_id is not None else None,
        "errorMessage": message,
        **({"interfaceConfigRef": config_ref} if isinstance(config_ref, dict) else {}),
    }


async def find_confirmation(
    session: AsyncSession, requirement_id: str, confirmation_id: str
) -> ApiInterfaceMatchConfirmation | None:
    return await session.scalar(
        select(ApiInterfaceMatchConfirmation)
        .join(
            ApiInterfaceMatchRun,
            ApiInterfaceMatchRun.run_id == ApiInterfaceMatchConfirmation.run_id,
        )
        .where(
            ApiInterfaceMatchRun.requirement_id == requirement_id,
            ApiInterfaceMatchConfirmation.confirmation_id == confirmation_id,
        )
    )


async def find_run(
    session: AsyncSession, requirement_id: str, run_id: str | None = None, *, lock: bool = False
) -> ApiInterfaceMatchRun | None:
    query = select(ApiInterfaceMatchRun).where(
        ApiInterfaceMatchRun.requirement_id == requirement_id
    )
    if run_id is not None:
        query = query.where(ApiInterfaceMatchRun.run_id == run_id)
    else:
        query = (
            query.join(AiGenerationAttempt, AiGenerationAttempt.id == ApiInterfaceMatchRun.run_id)
            .order_by(AiGenerationAttempt.attempt_no.desc(), ApiInterfaceMatchRun.run_id.desc())
            .limit(1)
        )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await session.scalar(query)


async def run_output(
    session: AsyncSession, run: ApiInterfaceMatchRun, *, lock: bool = False
) -> tuple[AiGenerationAttempt, AiGenerationCandidate | None, ApiInterfaceMatchConfirmation | None]:
    # Completion atomically creates the immutable candidate with the attempt state.
    query = (
        select(AiGenerationAttempt, AiGenerationCandidate, ApiInterfaceMatchConfirmation)
        .outerjoin(
            AiGenerationCandidate,
            AiGenerationCandidate.current_attempt_id == AiGenerationAttempt.id,
        )
        .outerjoin(
            ApiInterfaceMatchConfirmation,
            ApiInterfaceMatchConfirmation.run_id == AiGenerationAttempt.id,
        )
        .where(AiGenerationAttempt.id == run.run_id)
    )
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    attempt, candidate, confirmation = (await session.execute(query)).one()
    return attempt, candidate, confirmation


async def read_match_recovery_status(
    session: AsyncSession, requirement_id: str, run_id: str | None
) -> tuple[str, str, str | None, str | None] | None:
    run = ApiInterfaceMatchRun
    attempt = AiGenerationAttempt
    candidate = AiGenerationCandidate
    confirmation = ApiInterfaceMatchConfirmation
    query = (
        select(run.run_id, attempt.status, candidate.disposition, confirmation.confirmation_id)
        .select_from(run)
        .join(attempt, attempt.id == run.run_id)
        .outerjoin(candidate, candidate.current_attempt_id == attempt.id)
        .outerjoin(confirmation, confirmation.run_id == run.run_id)
        .where(run.requirement_id == requirement_id)
        .order_by(attempt.attempt_no.desc(), run.run_id.desc())
        .limit(1)
    )
    if run_id is not None:
        query = query.where(run.run_id == run_id)
    return (await session.execute(query)).tuples().one_or_none()


async def lock_repository_bindings(
    session: AsyncSession, requirement_id: str, project_id: str
) -> dict[str, tuple[SoftwareRepository, str]]:
    repositories = await session.scalars(
        select(SoftwareRepository)
        .where(
            SoftwareRepository.project_id == project_id,
            SoftwareRepository.software_repository_id.in_(
                select(RequirementSoftwareRepository.software_repository_id).where(
                    RequirementSoftwareRepository.requirement_id == requirement_id
                )
            ),
        )
        .order_by(SoftwareRepository.software_repository_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    by_id = {row.software_repository_id: row for row in repositories}
    rows = await session.execute(
        select(
            RequirementSoftwareRepository.software_repository_id,
            RequirementSoftwareRepository.branch,
        )
        .where(
            RequirementSoftwareRepository.requirement_id == requirement_id,
        )
        .order_by(RequirementSoftwareRepository.software_repository_id)
        .with_for_update()
    )
    associations = dict(rows.tuples().all())
    if associations.keys() != by_id.keys():
        raise SourceClosureError("source_stale")
    return {
        repository_id: (by_id[repository_id], branch)
        for repository_id, branch in associations.items()
    }


def interface_summary(
    row: ApiInterface, repository: SoftwareRepository, *, dependency_fields: bool = False
) -> dict[str, Any]:
    repositories, definitions = project_api_generation_snapshot(
        [row.interface_id], [row], [repository]
    )
    definition = definitions[0]
    body = definition["bodySchema"]
    response = definition["responseSchema"]
    body_fields = body.get("properties", {}) if isinstance(body, dict) else {}
    response_properties = response.get("properties", {}) if isinstance(response, dict) else {}
    summary = {
        **{
            key: definition[key]
            for key in (
                "interfaceId",
                "softwareRepositoryId",
                "softwareRepositoryName",
                "name",
                "method",
                "path",
                "fullPath",
            )
        },
        "recordVersion": row.version,
        "sourceVersion": row.source_version or None,
        "definitionDigest": digest({"interface": definition, "repository": repositories[0]}),
        "description": row.description[:400],
        "tags": [value[:80] for value in (row.tags_json or [])[:20]],
        "requestSummary": {
            "bodyType": row.body_type,
            "fields": list(body_fields)[:30] if isinstance(body_fields, dict) else [],
            "query": [str(param.get("name", ""))[:100] for param in definition["query"][:20]],
        },
        "responseSummary": {
            "status": row.response_status,
            "fields": list(response_properties)[:30]
            if isinstance(response_properties, dict)
            else [],
        },
        "summaryTruncated": True,
        "generatable": row.body_type in {"none", "json", "form", "raw"}
        and row.method in {"GET", "POST", "PUT", "PATCH", "DELETE"}
        and (
            row.body_type != "json"
            or (
                (not isinstance(body, dict) or body.get("type") in (None, "object"))
                and (row.body_example_json is None or isinstance(row.body_example_json, dict))
            )
        ),
    }
    if dependency_fields:
        summary["requestSummary"]["pointers"] = [
            {"pointer": pointer_text(path), "type": kind, "required": required}
            for path, (kind, required) in islice(request_fields(definition, set()).items(), 30)
        ]
        summary["responseSummary"]["pointers"] = [
            {"pointer": pointer_text(path), "type": kind}
            for path, kind in islice(response_fields(response), 30)
        ]
    return summary


async def read_interface_summaries(
    session: AsyncSession, project_id: str, identifiers: set[str]
) -> dict[str, dict[str, Any]]:
    return {
        row.interface_id: interface_summary(row, repo)
        for row, repo in await read_project_interface_rows(session, project_id, identifiers)
    }


async def read_dependency_definitions(
    session: AsyncSession, project_id: str, identifiers: set[str]
) -> dict[str, dict[str, Any]]:
    definitions = {}
    for row, repository in await read_project_interface_rows(session, project_id, identifiers):
        repositories, interfaces = project_api_generation_snapshot(
            [row.interface_id], [row], [repository]
        )
        definition = interfaces[0]
        definitions[row.interface_id] = {
            **definition,
            "recordVersion": row.version,
            "definitionDigest": digest({"interface": definition, "repository": repositories[0]}),
        }
    return definitions


async def read_locked_definition_versions(
    session: AsyncSession, identifiers: list[str]
) -> dict[str, int]:
    """Read versions of the definitions already locked by the adoption check."""
    rows = await session.execute(
        select(ApiInterface.interface_id, ApiInterface.version)
        .where(ApiInterface.interface_id.in_(identifiers))
        .with_for_update()
    )
    return dict(rows.tuples().all())


async def read_project_interface_rows(
    session: AsyncSession, project_id: str, identifiers: set[str]
) -> list[tuple[ApiInterface, SoftwareRepository]]:
    if not identifiers:
        return []
    rows = await session.execute(
        select(ApiInterface, SoftwareRepository)
        .join(
            SoftwareRepository,
            SoftwareRepository.software_repository_id == ApiInterface.software_repository_id,
        )
        .where(
            ApiInterface.interface_id.in_(identifiers), SoftwareRepository.project_id == project_id
        )
    )
    return list(rows.tuples())


async def read_direct_references(
    session: AsyncSession,
    repositories: dict[str, SoftwareRepository],
    references: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Read only keys that can match evidence, including repo-relative forms of full paths."""
    identifiers = {
        ref["interfaceId"]
        for ref in references
        if ref["kind"] == "interface_id" and ref.get("interfaceId")
    }
    keys = set()
    for ref in references:
        if ref["kind"] != "method_path" or not ref.get("method") or not ref.get("path"):
            continue
        try:
            path = normalize_path(ref["path"])
        except ValueError:
            continue
        for repository_id, repository in repositories.items():
            if ref.get("softwareRepositoryId") not in (None, repository_id):
                continue
            method = ref["method"].upper()
            keys.add((repository_id, method, path_key(path)))
            base = repository.base_path.rstrip("/")
            if base and path.startswith(base + "/"):
                keys.add((repository_id, method, path_key(path[len(base) :])))
    query = select(
        ApiInterface.interface_id,
        ApiInterface.software_repository_id,
        ApiInterface.method,
        ApiInterface.path,
    )
    identity = tuple_(
        ApiInterface.software_repository_id, ApiInterface.method, ApiInterface.path_key
    )
    rows: set[tuple[str, str, str, str]] = set()
    for batch in batched(sorted(identifiers), 200):
        rows.update(
            (
                await session.execute(
                    query.where(
                        ApiInterface.software_repository_id.in_(repositories),
                        ApiInterface.interface_id.in_(batch),
                    )
                )
            ).tuples()
        )
    for key_batch in batched(sorted(keys), 200):
        rows.update((await session.execute(query.where(identity.in_(key_batch)))).tuples())
    return [
        {
            "interfaceId": identifier,
            "softwareRepositoryId": repository_id,
            "method": method,
            "path": path,
            "fullPath": repositories[repository_id].base_path.rstrip("/") + path,
        }
        for identifier, repository_id, method, path in rows
    ]


async def read_repository_page(
    session: AsyncSession, repository_id: str, after: str, remaining: int
) -> list[ApiInterface]:
    return list(
        await session.scalars(
            select(ApiInterface)
            .where(
                ApiInterface.software_repository_id == repository_id,
                ApiInterface.interface_id > after,
            )
            .order_by(ApiInterface.interface_id)
            .limit(min(CATALOG_PAGE, remaining))
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    )


async def read_catalog(
    session: AsyncSession,
    repositories: dict[str, SoftwareRepository],
    status: list[dict[str, Any]],
    *,
    dependency_fields: bool = False,
) -> list[dict[str, Any]]:
    catalog: list[dict[str, Any]] = []
    total_bytes = 0
    for entry in status:
        if entry["status"] != "complete":
            continue
        repo_id = entry["softwareRepositoryId"]
        page_rows: list[dict[str, Any]] = []
        size = 0
        try:
            async with session.begin_nested():
                cursor = ""
                while True:
                    rows = await read_repository_page(
                        session, repo_id, cursor, CATALOG_REPOSITORY_LIMIT + 1 - len(page_rows)
                    )
                    if not rows:
                        break
                    for row in rows:
                        summary = interface_summary(
                            row, repositories[repo_id], dependency_fields=dependency_fields
                        )
                        size += len(json.dumps(summary, ensure_ascii=False).encode())
                        if (
                            len(page_rows) == CATALOG_REPOSITORY_LIMIT
                            or total_bytes + size > CATALOG_BYTE_LIMIT
                        ):
                            entry["status"] = "limited"
                            break
                        page_rows.append(summary)
                        cursor = row.interface_id
                    if entry["status"] == "limited":
                        break
        except DBAPIError as exc:
            if exc.connection_invalidated or (getattr(exc.orig, "args", ()) or (0,))[0] in {
                1205,
                1213,
            }:
                raise
            logger.warning(
                "api_match_catalog_query_failed repository_id=%s error_type=%s",
                repo_id,
                type(exc).__name__,
            )
            entry["status"] = "failed"
            continue
        if not page_rows and entry["status"] == "complete":
            entry["status"] = "empty"
        catalog.extend(page_rows)
        total_bytes += size
    return catalog
