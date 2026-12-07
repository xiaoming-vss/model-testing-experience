"""Multipart file parts for API cases: binding, release and run-time checks."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.core.utc import naive_utcnow
from testing_agent.models.api_case import ApiCase
from testing_agent.models.stored_file import StoredFile
from testing_agent.services.stored_file import StoredFileService
from testing_agent.services.test_data import is_shared_file, metadata_matches, shared_version

MAX_CASE_FILE_PARTS = 10
MAX_CASE_FILES_BYTES = 100 * 1024 * 1024


def _ref_value(ref: Any, key: str) -> str:
    if isinstance(ref, dict):
        value = ref.get(key)
    else:
        value = getattr(ref, key, None)
    return str(value or "").strip()


def _metadata(
    field: str,
    *,
    file_id: str = "",
    filename: str = "",
    content_type: str = "",
    size: int = 0,
    sha256: str = "",
) -> dict[str, Any]:
    return {
        "field": field,
        "fileId": file_id,
        "filename": filename,
        "contentType": content_type,
        "size": size,
        "sha256": sha256,
    }


async def bind_case_files(
    files: StoredFileService | None,
    user_id: str,
    project_id: str,
    case_id: str,
    refs: Sequence[Any],
    *,
    current_file_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Attach uploaded files to a multipart case and return frozen metadata."""

    if len(refs) > MAX_CASE_FILE_PARTS:
        raise dynamic_error(
            ErrBadRequest, f"单个 API 用例最多关联 {MAX_CASE_FILE_PARTS} 个文件部件"
        )
    if files is None:
        raise RuntimeError("文件服务未配置")
    bound: list[dict[str, Any]] = []
    seen: set[str] = set()
    total = 0
    for ref in refs:
        field = _ref_value(ref, "field")
        if not field:
            raise dynamic_error(ErrBadRequest, "文件部件字段名不能为空")
        file_id = _ref_value(ref, "fileId") or _ref_value(ref, "file_id")
        if not file_id:
            bound.append(_metadata(field))
            continue
        if file_id in seen:
            raise dynamic_error(ErrBadRequest, f"文件部件重复引用同一文件: {file_id}")
        seen.add(file_id)
        row = await files.get(file_id)
        version = None
        if row.purpose == "test_data":
            version = await shared_version(files.session, row, project_id)
        else:
            if (
                row.project_id == project_id
                and row.resource_id == case_id
                and row.status in {"attached", "archived"}
                and file_id not in (current_file_ids or set())
            ):
                raise dynamic_error(ErrBadRequest, "测试文件已从用例移除，请重新上传")
            row = await files.attach(
                user_id,
                file_id,
                project_id,
                "api_case",
                case_id,
                purpose="api_case_file",
            )
        total += row.size
        bound.append(
            _metadata(
                field,
                file_id=row.file_id,
                filename=row.filename,
                content_type=row.content_type or "",
                size=row.size,
                sha256=row.sha256,
            )
        )
        if version is not None:
            bound[-1]["testDataVersion"] = version
    if total > MAX_CASE_FILES_BYTES:
        raise dynamic_error(ErrBadRequest, "API 用例文件部件总大小超过 100MB 限制")
    return bound


async def release_case_files(
    session: AsyncSession, case_id: str, keep_file_ids: set[str] | None = None
) -> None:
    """Make removed private files due; the collector checks frozen run dependencies."""

    keep = keep_file_ids or set()
    rows = (
        await session.scalars(
            select(StoredFile)
            .where(
                StoredFile.resource_type == "api_case",
                StoredFile.resource_id == case_id,
                StoredFile.purpose == "api_case_file",
            )
            .order_by(StoredFile.file_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).all()
    now = naive_utcnow()
    for row in rows:
        if row.file_id in keep:
            continue
        if row.status != "attached":
            row.status = "deleting"
        if row.expires_at > now:
            row.expires_at = now


async def ensure_case_files_bound(
    session: AsyncSession,
    cases: Sequence[ApiCase],
    project_id: str,
) -> None:
    """Reject a run while any multipart part is unbound or its file is unusable."""

    missing: list[str] = []
    referenced: list[tuple[str, ApiCase, dict[str, Any]]] = []
    for case in cases:
        for item in getattr(case, "files_json", None) or []:
            if not isinstance(item, dict):
                continue
            field = str(item.get("field") or "").strip()
            file_id = str(item.get("fileId") or "").strip()
            if not file_id:
                missing.append(f"{case.name}:{field}")
                continue
            referenced.append((file_id, case, item))
    if missing:
        raise dynamic_error(
            ErrBadRequest,
            "以下文件部件尚未绑定测试文件：" + "、".join(missing),
        )
    if not referenced:
        return
    rows = (
        await session.scalars(
            select(StoredFile)
            .where(StoredFile.file_id.in_({item[0] for item in referenced}))
            .order_by(StoredFile.file_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    ).all()
    by_id = {row.file_id: row for row in rows}
    for file_id, case, item in referenced:
        row = by_id.get(file_id)
        owned = row is not None and (
            is_shared_file(row, project_id)
            or (row.purpose, row.resource_type, row.resource_id)
            == ("api_case_file", "api_case", case.case_id)
        )
        if (
            row is None
            or row.status != "attached"
            or not owned
            or row.project_id != project_id
            or not metadata_matches(row, item)
        ):
            raise dynamic_error(
                ErrBadRequest,
                f"用例 {case.name} 的文件部件不可用: {item.get('field') or file_id}",
            )
