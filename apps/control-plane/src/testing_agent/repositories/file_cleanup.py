"""Bounded cleanup claims and historical-reference facts."""

from datetime import datetime

from sqlalchemy import and_, delete, exists, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from testing_agent.models.api_case import ApiCase
from testing_agent.models.bug import Bug
from testing_agent.models.file_verification import FileVerification
from testing_agent.models.stored_file import StoredFile


class FileCleanupRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def candidates(
        self, bucket: str, now: datetime, *, staging: bool, limit: int
    ) -> list[StoredFile]:
        conditions = [
            StoredFile.bucket == bucket,
            StoredFile.expires_at < now,
            or_(StoredFile.cleanup_until.is_(None), StoredFile.cleanup_until <= now),
        ]
        if staging:
            conditions += [
                StoredFile.status.in_(["attached", "archived"]),
                StoredFile.staging_key != "",
            ]
        else:
            bound: ColumnElement[bool]
            if self.session.get_bind().dialect.name == "sqlite":
                parts = func.json_each(ApiCase.files_json).table_valued("value", "type")
                bound = exists(
                    select(1)
                    .select_from(parts)
                    .where(
                        parts.c.type == "object",
                        or_(
                            func.json_extract(parts.c.value, "$.fileId") == StoredFile.file_id,
                            func.json_extract(parts.c.value, "$.file_id") == StoredFile.file_id,
                        ),
                    )
                    .correlate(ApiCase, StoredFile)
                )
            else:
                bound = or_(
                    func.json_contains(
                        ApiCase.files_json, func.json_object("fileId", StoredFile.file_id)
                    )
                    == 1,
                    func.json_contains(
                        ApiCase.files_json, func.json_object("file_id", StoredFile.file_id)
                    )
                    == 1,
                )
            current_api_binding = exists(
                select(1)
                .where(
                    ApiCase.case_id == StoredFile.resource_id,
                    ApiCase.body_type == "multipart",
                    bound,
                )
                .correlate(StoredFile)
            )
            conditions += [
                or_(
                    StoredFile.status.in_(["pending", "ready", "deleting"]),
                    and_(
                        StoredFile.status == "attached",
                        StoredFile.purpose == "api_case_file",
                        StoredFile.resource_type == "api_case",
                        ~current_api_binding,
                    ),
                ),
                ~exists().where(
                    FileVerification.operation_id == StoredFile.verification_id,
                    FileVerification.state == "running",
                ),
            ]
        return list(
            await self.session.scalars(
                select(StoredFile)
                .where(*conditions)
                .order_by(StoredFile.expires_at, StoredFile.id)
                .limit(limit)
                .with_for_update(skip_locked=True)
                .execution_options(populate_existing=True)
            )
        )

    async def existing_bugs(self, rows: list[StoredFile]) -> set[tuple[str, str]]:
        keys = [
            (row.project_id, row.resource_id)
            for row in rows
            if row.resource_type == "bug"
            and row.status == "deleting"
            and row.completed_at is not None
        ]
        if not keys:
            return set()
        result = await self.session.execute(
            select(Bug.project_id, Bug.bug_id).where(tuple_(Bug.project_id, Bug.bug_id).in_(keys))
        )
        return {(project, bug) for project, bug in result}

    async def live_keys(self, bucket: str, keys: list[str]) -> set[str]:
        if not keys:
            return set()
        return set(
            await self.session.scalars(
                select(StoredFile.object_key).where(
                    StoredFile.bucket == bucket,
                    StoredFile.object_key.in_(keys),
                    StoredFile.status.in_(["pending", "ready", "attached", "archived"]),
                )
            )
        )

    async def retire_publication(self, row: StoredFile) -> None:
        """Forget only a settled publication in the same transaction as its file."""
        await self.session.execute(
            delete(FileVerification).where(
                FileVerification.file_id == row.file_id,
                FileVerification.bucket == row.bucket,
                FileVerification.object_key == row.object_key,
                FileVerification.state == "published",
                FileVerification.settled_at.is_not(None),
            )
        )

    async def current(self, file_id: str) -> StoredFile | None:
        return await self.session.scalar(
            select(StoredFile)
            .where(StoredFile.file_id == file_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
