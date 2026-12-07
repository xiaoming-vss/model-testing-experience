import asyncio
from typing import Any

# transaction-bound: 发布需要在同一事务锁定资产首版并提交版本和对象关联。
from botocore.exceptions import BotoCoreError, ClientError
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import AppError, ErrForbidden, ErrNotFound
from testing_agent.core.sid import new_id
from testing_agent.core.utc import naive_utcnow
from testing_agent.models.stored_file import StoredFile
from testing_agent.models.test_data_version import TestDataVersion
from testing_agent.repositories import test_data as repo
from testing_agent.schemas.test_data import TestDataPublication
from testing_agent.services.project_access import require_project_id
from testing_agent.services.stored_file import StoredFileService


def is_shared_file(row: StoredFile, project_id: str) -> bool:
    return (
        row.project_id == project_id
        and row.status == "attached"
        and row.purpose == "test_data"
        and row.resource_type == "test_data"
        and bool(row.resource_id)
    )


async def shared_version(session: AsyncSession, row: StoredFile, project_id: str) -> int:
    if row.project_id != project_id:
        raise ErrForbidden()
    version = (
        await repo.version_for_file(session, row.file_id)
        if is_shared_file(row, project_id)
        else None
    )
    if version is None or version.asset_id != row.resource_id:
        raise ErrNotFound()
    return version.number


def file_metadata(row: StoredFile) -> dict[str, Any]:
    return {
        "fileId": row.file_id,
        "filename": row.filename,
        "size": row.size,
        "contentType": row.content_type,
        "sha256": row.sha256,
    }


def metadata_matches(row: StoredFile, metadata: dict[str, Any]) -> bool:
    return all(
        metadata.get(key) == value
        for key, value in file_metadata(row).items()
        if key != "contentType"
    )


def version_payload(version: TestDataVersion, row: StoredFile) -> dict[str, Any]:
    return {
        **file_metadata(row),
        "number": version.number,
        "uploadedAt": row.completed_at or row.created_at,
    }


async def require_readable(files: StoredFileService, row: StoredFile) -> None:
    try:
        readable = await asyncio.to_thread(
            files.storage.sealed_object_readable, row.object_key, row.size
        )
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") not in {
            "404",
            "NoSuchKey",
            "NotFound",
            "InvalidRange",
        }:
            raise AppError(503, "文件存储暂不可读取，请稍后重试", 503) from None
        readable = False
    except BotoCoreError:
        raise AppError(503, "文件存储暂不可读取，请稍后重试", 503) from None
    if not readable:
        raise AppError(409, "已核验的文件不可读取，请重新上传", 409)


class TestDataService:
    def __init__(self, files: StoredFileService) -> None:
        self.files = files
        self.session = files.session

    async def list(
        self, user_id: str, project_id: str, search: str, page: int, page_size: int
    ) -> dict[str, Any]:
        await require_project_id(self.session, user_id, project_id, "read")
        rows, names, total = await repo.page_assets(
            self.session, project_id, search.strip(), page, page_size
        )
        return {
            "items": [
                {
                    "assetId": version.asset_id,
                    "name": names[version.asset_id],
                    "latest": version_payload(version, row),
                }
                for version, row in rows
            ],
            "total": total,
        }

    async def detail(self, user_id: str, project_id: str, asset_id: str) -> dict[str, Any]:
        await require_project_id(self.session, user_id, project_id, "read")
        rows = await repo.asset_versions(self.session, project_id, asset_id)
        if not rows:
            raise ErrNotFound()
        versions = {row.file_id: version.number for version, row in rows}
        references: list[dict[str, Any]] = []
        async for domain, (case_id, name, suite_id, inputs) in repo.current_reference_inputs(
            self.session, project_id
        ):
            for index, entry in enumerate(inputs or [], 1):
                if not isinstance(entry, dict):
                    continue
                if domain == "ui" and entry.get("keyword") != "upload_file":
                    continue
                file = entry.get("testDataFile") if domain == "ui" else entry
                if not isinstance(file, dict) or not isinstance(file.get("fileId"), str):
                    continue
                number = versions.get(file["fileId"])
                if number is not None:
                    location = {
                        "api": entry.get("field") or "",
                        "ui": f"步骤 {index} · {entry.get('stepName') or '上传文件'}",
                        "perf": entry.get("filename") or "",
                    }[domain]
                    references.append(
                        {
                            "domain": domain,
                            "caseId": case_id,
                            "caseName": name,
                            "suiteId": suite_id,
                            "location": location,
                            "version": number,
                        }
                    )
        return {
            "assetId": asset_id,
            "name": rows[-1][1].filename,
            "latest": version_payload(*rows[0]),
            "versions": [version_payload(*record) for record in rows],
            "references": references,
        }

    async def publish(
        self, user_id: str, project_id: str, body: TestDataPublication
    ) -> dict[str, Any]:
        await require_project_id(self.session, user_id, project_id, "write")
        row = await self.files.get(body.file_id, lock=True)
        if row.project_id != project_id or row.uploaded_by != user_id:
            raise ErrForbidden()
        existing = (
            await repo.version_for_file(self.session, row.file_id, lock=True)
            if is_shared_file(row, project_id)
            else None
        )
        if existing:
            if (body.asset_id is None and existing.number != 1) or (
                body.asset_id is not None and existing.asset_id != body.asset_id
            ):
                raise ErrNotFound()
            await require_readable(self.files, row)
            payload = {"assetId": existing.asset_id, "version": version_payload(existing, row)}
            await self.session.commit()
            return payload
        if row.status != "ready" or row.purpose != "test_data" or row.expires_at <= naive_utcnow():
            raise AppError(409, "文件未完成上传或不可关联", 409)
        asset_id = body.asset_id or new_id()
        if body.asset_id and not await repo.lock_asset(self.session, project_id, asset_id):
            raise ErrNotFound()
        await require_readable(self.files, row)
        number = await repo.next_version_number(self.session, asset_id) if body.asset_id else 1
        await self.files.attach(
            user_id, row.file_id, project_id, "test_data", asset_id, purpose="test_data"
        )
        version = TestDataVersion(asset_id=asset_id, file_id=row.file_id, number=number)
        self.session.add(version)
        payload = {"assetId": asset_id, "version": version_payload(version, row)}
        await self.session.commit()
        return payload
