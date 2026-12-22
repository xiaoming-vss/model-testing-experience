from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from testing_agent.core.errors import (
    AppError,
    ErrBadRequest,
    ErrNotFound,
    ErrRequirementFileMissing,
    ErrRequirementNameAlreadyUse,
)
from testing_agent.core.sid import new_id
from testing_agent.models.requirement import Requirement
from testing_agent.repositories.generation_document_invalidation import (
    invalidate_document_dependents,
)
from testing_agent.repositories.generation_schema import candidate_schema_installed
from testing_agent.repositories.requirement import RequirementRepository
from testing_agent.schemas.requirement import (
    CreateRequirementRequest,
    RequirementListItemResponse,
    RequirementMetadataResponse,
    RequirementOptionResponse,
    RequirementResponse,
    UpdateRequirementRequest,
)
from testing_agent.services.binding_summary import load_code_binding_summaries
from testing_agent.services.common import list_payload, paged_payload
from testing_agent.services.name_conflict import rollback_on_name_conflict
from testing_agent.services.project_access import ProjectAction
from testing_agent.services.resource_deletion import ResourceDeletion, SqlResourceDeletion
from testing_agent.services.sprint import SprintService


def dump_requirement(requirement: Requirement) -> dict:
    return RequirementResponse.model_validate(requirement).model_dump(by_alias=True, mode="json")


def _validate_document_type(document_type: str, filename: str) -> None:
    _, dot, suffix = filename.rpartition(".")
    expected = {"docx": "docx", "html": "richtext"}.get(suffix.lower()) if dot else None
    if document_type != expected:
        raise AppError(
            400,
            "documentType 与需求正文文件格式不一致（docx 对应 .docx，richtext 对应 .html）",
            400,
        )


class RequirementService:
    def __init__(
        self,
        requirements: RequirementRepository,
        sprints: SprintService,
        files=None,
        *,
        deletion: ResourceDeletion | None = None,
        initialize_generation: Callable[[Requirement, str, str], Awaitable[None]] | None = None,
    ) -> None:
        self.deletion = deletion or SqlResourceDeletion()
        self.requirements = requirements
        self.sprints = sprints
        self.files = files
        self.initialize_generation = initialize_generation

    async def get_accessible_entity(
        self, user_id: str, requirement_id: str, *, action: ProjectAction = "read"
    ) -> Requirement:
        requirement = await self.requirements.get_active_by_id(requirement_id)
        if requirement is None:
            raise ErrNotFound()
        await self.sprints.get_accessible_entity(user_id, requirement.sprint_id, action=action)
        return requirement

    async def create(
        self,
        user_id: str,
        sprint_id: str,
        body: CreateRequirementRequest,
    ) -> dict:
        async with rollback_on_name_conflict(self.requirements):
            requirement = await self.stage_create(user_id, sprint_id, body)
            await self.requirements.commit()
        await self.requirements.refresh(requirement)
        return dump_requirement(requirement)

    async def stage_create(
        self, user_id: str, sprint_id: str, body: CreateRequirementRequest
    ) -> Requirement:
        """Stage the requirement, its document and initial generation chains together."""
        sprint = await self.sprints.get_accessible_entity(user_id, sprint_id, action="write")
        existing = await self.requirements.get_active_by_sprint_and_name(sprint_id, body.name)
        if existing is not None:
            raise ErrRequirementNameAlreadyUse()
        if (
            self.initialize_generation is not None
            and self.requirements.session is not None
            and not await candidate_schema_installed(self.requirements.session)
        ):
            raise AppError(400, "请先升级候选数据表", 400)
        requirement = Requirement(
            requirement_id=new_id(),
            sprint_id=sprint_id,
            name=body.name,
            document_type=body.document_type,
            document_content="",
        )
        if body.document_file_id:
            await self._attach_file(user_id, requirement, body.document_file_id, sprint.project_id)
        elif body.document_content:
            raise AppError(400, "请先上传需求原文件到 S3，再提交 documentFileId", 400)
        self.requirements.add(requirement)
        if self.initialize_generation is not None:
            await self.initialize_generation(requirement, sprint.project_id, user_id)
        return requirement

    async def list(
        self, user_id: str, sprint_id: str, page: int = 1, page_size: int = 20
    ) -> dict[str, Any]:
        if page < 1 or not 1 <= page_size <= 100:
            raise ErrBadRequest()
        await self.sprints.get_accessible_entity(user_id, sprint_id, action="read")
        total, rows = await self.requirements.list_sprint_page(sprint_id, page, page_size)
        items = [
            RequirementMetadataResponse.model_validate(dict(row)).model_dump(
                by_alias=True, mode="json"
            )
            for row in rows
        ]
        return paged_payload(items, total)

    async def list_project(
        self, user_id: str, project_id: str, sprint_id: str | None, page: int, page_size: int
    ) -> dict[str, Any]:
        await self.sprints.projects.get_accessible_entity(user_id, project_id, action="read")
        if sprint_id is not None:
            sprint = await self.sprints.get_accessible_entity(user_id, sprint_id, action="read")
            if sprint.project_id != project_id:
                raise ErrNotFound()
        total, rows = await self.requirements.list_project_page(
            project_id, sprint_id, page, page_size
        )
        code_bindings = await load_code_binding_summaries(
            self.requirements.session, [row["requirement_id"] for row in rows]
        )
        items = [
            RequirementListItemResponse.model_validate(
                {
                    **row,
                    "code_bindings": code_bindings.get(row["requirement_id"], []),
                }
            ).model_dump(by_alias=True, mode="json")
            for row in rows
        ]
        return {"items": items, "total": total}

    async def list_options(self, user_id: str, project_id: str) -> dict[str, Any]:
        await self.sprints.projects.get_accessible_entity(user_id, project_id, action="read")
        rows = await self.requirements.list_options_by_project(project_id)
        return list_payload(
            [
                RequirementOptionResponse.model_validate(row).model_dump(by_alias=True, mode="json")
                for row in rows
            ]
        )

    async def get(self, user_id: str, requirement_id: str) -> dict:
        return dump_requirement(
            await self.get_accessible_entity(user_id, requirement_id, action="read")
        )

    async def update(
        self,
        user_id: str,
        requirement_id: str,
        body: UpdateRequirementRequest,
    ) -> dict:
        probe = await self.requirements.get_active_by_id(requirement_id)
        if probe is None:
            raise ErrNotFound()
        sprint = await self.sprints.lock_write_access(user_id, probe.sprint_id)
        requirement = await self.requirements.get_for_update(requirement_id)
        if requirement is None or requirement.sprint_id != sprint.sprint_id:
            raise ErrNotFound()
        before_document = tuple(
            getattr(requirement, field, "")
            for field in ("document_type", "document_file_id", "document_filename", "document_hash")
        )
        fields = body.model_fields_set
        file_id = body.document_file_id if "document_file_id" in fields else None
        if "document_type" in fields:
            if body.document_type is None:
                raise ErrBadRequest()
            if not file_id and requirement.document_file_id:
                if self.files is None:
                    raise ErrBadRequest()
                attached = await self.files.get(requirement.document_file_id, lock=True)
                _validate_document_type(body.document_type, attached.filename)
            requirement.document_type = body.document_type
        async with rollback_on_name_conflict(self.requirements):
            if "name" in fields:
                if body.name is None:
                    raise ErrBadRequest()
                requirement.name = body.name
            if file_id:
                await self._attach_file(
                    user_id, requirement, file_id, sprint.project_id, lock_access=True
                )
            elif "document_content" in fields and body.document_content is not None:
                from testing_agent.domain.requirement_artifacts import requirement_content

                try:
                    requirement.document_content = requirement_content(body.document_content)
                except ValueError as exc:
                    raise AppError(400, str(exc), 400) from exc
            after_document = tuple(
                getattr(requirement, field, "")
                for field in (
                    "document_type",
                    "document_file_id",
                    "document_filename",
                    "document_hash",
                )
            )
            if before_document != after_document and self.requirements.session is not None:
                await invalidate_document_dependents(self.requirements.session, requirement_id)
            await self.requirements.commit()
        await self.requirements.refresh(requirement)
        return dump_requirement(requirement)

    async def delete(self, user_id: str, requirement_id: str) -> dict:
        requirement = await self.get_accessible_entity(user_id, requirement_id, action="write")
        await self.deletion.delete(self.requirements.session, requirement)
        await self.requirements.commit()
        return {}

    async def get_download(self, user_id: str, requirement_id: str) -> Requirement:
        requirement = await self.get_accessible_entity(user_id, requirement_id, action="read")
        if not getattr(requirement, "document_file_id", ""):
            raise ErrRequirementFileMissing()
        return requirement

    async def download_document(self, user_id: str, requirement_id: str) -> dict:
        requirement = await self.get_download(user_id, requirement_id)
        if self.files is None:
            raise ErrBadRequest()
        return await self.files.download(user_id, requirement.document_file_id)

    async def _attach_file(
        self,
        user_id: str,
        requirement: Requirement,
        file_id: str,
        project_id: str,
        *,
        lock_access: bool = False,
    ) -> None:
        if self.files is None:
            raise ErrBadRequest()
        row = await self.files.attach(
            user_id,
            file_id,
            project_id,
            "requirement",
            requirement.requirement_id,
            purpose="requirement",
            lock_access=lock_access,
        )
        _validate_document_type(requirement.document_type, row.filename)
        if requirement.document_type == "richtext":
            from testing_agent.domain.rich_text import extract_file_ids

            content = await asyncio.to_thread(self.files.storage.read_text, row.object_key)
            for image_id in extract_file_ids(content):
                image = await self.files.attach(
                    user_id,
                    image_id,
                    project_id,
                    "requirement",
                    requirement.requirement_id,
                    purpose="attachment",
                    lock_access=lock_access,
                )
                if image.content_type not in {"image/png", "image/jpeg"}:
                    raise AppError(400, "需求图片仅支持 PNG 或 JPEG", 400)
        requirement.document_file_id = row.file_id
        requirement.document_filename = row.filename
        requirement.document_hash = row.sha256
        requirement.document_content = ""
        requirement.document_download_url = (
            f"/v1/requirements/{requirement.requirement_id}/download"
        )
