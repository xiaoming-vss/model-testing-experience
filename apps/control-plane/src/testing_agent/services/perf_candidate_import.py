"""Apply formal performance assets in the caller's guarded import transaction."""

# transaction-bound: project data file locks must survive through the case and receipt writes.
import json
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.core.sid import new_id
from testing_agent.domain.generation_import_source import CurrentImportSource
from testing_agent.domain.perf_generation import assemble_cases
from testing_agent.models.perf_case import PerfCase
from testing_agent.repositories.perf_candidate_import import lock_performance_target
from testing_agent.schemas.perf_case import PerfDataFile


async def apply_performance_import(
    session: AsyncSession,
    source: CurrentImportSource,
    target_id: str,
    actor_id: str,
    confirm: bool,
    preview: bool,
    perf_files: dict[str, str],
) -> dict[str, Any]:
    from testing_agent.services.perf_case_spec import parse_case_yaml

    suite, rows = await lock_performance_target(session, source.requirement_id, target_id)
    from testing_agent.models.stored_file import StoredFile
    from testing_agent.services.perf_case import MAX_DATA_FILES, MAX_DATA_FILES_BYTES
    from testing_agent.services.test_data import file_metadata, shared_version

    src = source.source_snapshot["config"]["perfInput"]
    expected = {p["id"] + ":" + d["key"] for p in src["design"]["plans"] for d in p["datasets"]}
    if expected != perf_files.keys():
        raise dynamic_error(ErrBadRequest, "请为方案中的每个数据集选择版本")
    bound = {}
    for ref, file_id in sorted(perf_files.items(), key=lambda pair: pair[1]):
        row_file = await session.scalar(
            select(StoredFile).where(StoredFile.file_id == file_id).with_for_update()
        )
        if not row_file:
            raise ErrBadRequest()
        version = await shared_version(session, row_file, suite.project_id)
        bound[ref] = PerfDataFile.model_validate(
            {**file_metadata(row_file), "testDataVersion": version}
        )
    existing = {r.name.casefold(): r for r in rows}
    order = max((r.order_no for r in rows if r.suite_id == target_id), default=0)
    conflicts = []
    pending: dict[str, tuple[str, str]] = {}
    attachments = {}
    artifact = json.loads(source.content)
    for item, spec in zip(
        artifact["cases"],
        assemble_cases(src, artifact, {k: v.filename for k, v in bound.items()}),
        strict=True,
    ):
        name = spec["case"]["name"]
        key = name.casefold()
        if len(name) > 120 or key in pending:
            raise dynamic_error(ErrBadRequest, "性能用例名称过长或重复")
        content = yaml.safe_dump(spec, allow_unicode=True, sort_keys=False)
        parse_case_yaml(content)
        metadata = [v for k, v in bound.items() if k.startswith(item["planId"] + ":")]
        if (
            len(metadata) > MAX_DATA_FILES
            or sum(m.size for m in metadata) > MAX_DATA_FILES_BYTES
            or len({m.filename for m in metadata}) != len(metadata)
        ):
            raise dynamic_error(ErrBadRequest, "测试数据文件重名或超出限制")
        attachments[key] = metadata
        old = existing.get(key)
        if old:
            if old.suite_id != target_id or old.invalidated_at:
                raise dynamic_error(ErrBadRequest, "同名性能用例已失效或属于其他测试集，请改名")
            if metadata and old.data_files_json:
                previous = sorted(
                    (PerfDataFile.model_validate(item) for item in old.data_files_json),
                    key=lambda item: item.file_id,
                )
                # Bindings are locked in file ID order. Editors may attach them in any order.
                if previous != metadata:
                    raise dynamic_error(ErrBadRequest, "同名用例已有不同数据版本，请改名后导入")
            conflicts.append(
                {
                    "normalizedName": key,
                    "existingCase": {"name": old.name, "yaml": old.yaml},
                    "generatedCase": {"name": name, "yaml": content},
                }
            )
        pending[key] = (name, content)
    if preview or (conflicts and not confirm):
        return {"requiresConfirmation": bool(conflicts), "conflicts": conflicts}
    ids = []
    for key, (name, content) in pending.items():
        row = existing.get(key)
        if row is None:
            order += 1
            row = PerfCase(
                case_id=new_id(),
                project_id=suite.project_id,
                suite_id=target_id,
                order_no=order,
                created_by=actor_id,
            )
            session.add(row)
        else:
            row.version += 1
        row.name = name
        if metadata_for_case := attachments[key]:
            row.data_files_json = [
                item.model_dump(by_alias=True, exclude_none=True) for item in metadata_for_case
            ]
        row.yaml = content
        ids.append(row.case_id)
    await session.flush()
    return {
        "importChanges": [
            {"targetType": "perf_suite", "targetId": target_id, "changedCaseIds": ids}
        ]
    }
