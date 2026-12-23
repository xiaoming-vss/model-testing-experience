from __future__ import annotations

import builtins
from collections.abc import Sequence
from typing import Any

from testing_agent.core.errors import (
    ErrNotFound,
)
from testing_agent.core.sid import new_id
from testing_agent.domain.function_case_content import CaseContent, from_legacy, legacy_fields
from testing_agent.domain.function_case_query import FunctionCaseQuery
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.repositories.function_test_case import FunctionTestCaseRepository
from testing_agent.repositories.ui_coverage import function_coverage
from testing_agent.schemas.function_test_case import (
    FunctionCaseLibraryItem,
    FunctionCaseRequest,
    FunctionCaseResponse,
)
from testing_agent.services.case_lifecycle import (
    batch_set_invalidated,
)
from testing_agent.services.common import apply_patch, dump, list_payload, paged_payload
from testing_agent.services.function_case_access import FunctionCaseAccess
from testing_agent.services.project_access import (
    require_project_id,
)
from testing_agent.services.resource_deletion import ResourceDeletion, SqlResourceDeletion


class FunctionTestCaseService:
    def __init__(
        self,
        repository: FunctionTestCaseRepository,
        *,
        deletion: ResourceDeletion | None = None,
    ) -> None:
        self.repository = repository
        self.access = FunctionCaseAccess(repository)
        self.deletion = deletion or SqlResourceDeletion()

    async def create(self, user_id: str, suite_id: str, body: FunctionCaseRequest) -> dict:
        await self.access.get_accessible_suite(user_id, suite_id, action="write")
        case = FunctionTestCase(
            case_id=new_id(),
            suite_id=suite_id,
            **body.model_dump(by_alias=False),
        )
        self.repository.add(case)
        await self.repository.commit()
        await self.repository.refresh(case)
        return dump(FunctionCaseResponse, case)

    async def list(
        self,
        user_id: str,
        suite_id: str,
        *,
        ui_coverage: str = "all",
        invalidated: bool | None = None,
    ) -> dict[str, Any]:
        await self.access.get_accessible_suite(user_id, suite_id, action="read")
        rows = await self.repository.list_by_suite(
            suite_id, invalidated=invalidated, ui_coverage=ui_coverage
        )
        return list_payload(await self._views(rows, FunctionCaseResponse))

    async def list_project_cases(self, user_id: str, query: FunctionCaseQuery) -> dict[str, Any]:
        """项目范围内的用例检索：跨迭代 / 需求 / 测试集筛选并分页。"""
        await require_project_id(self.repository.session, user_id, query.project_id, action="read")
        cases, total = await self.repository.list_by_project(query)
        return paged_payload(await self._views(cases, FunctionCaseLibraryItem), total)

    async def _views(
        self, cases: Sequence[FunctionTestCase], schema: type[FunctionCaseResponse]
    ) -> builtins.list[dict]:
        coverage = await function_coverage(self.repository.session, cases)
        return [{**dump(schema, case), "uiCoverage": coverage[case.case_id]} for case in cases]

    async def get(self, user_id: str, case_id: str, *, ui_coverage: str = "all") -> dict:
        case = await self.access.get_accessible_entity(user_id, case_id, action="read")
        row = (await self._views([case], FunctionCaseResponse))[0]
        if ui_coverage not in ("all", row["uiCoverage"]["status"]):
            raise ErrNotFound()
        return row

    async def update(self, user_id: str, case_id: str, body: dict[str, Any]) -> dict:
        case = await self.access.get_accessible_entity(user_id, case_id, action="write")
        structured = body.get("content")
        if structured is not None:
            case.content_json = CaseContent.model_validate(structured).model_dump()
        elif body.keys() & {"preconditions", "steps", "expected_results", "expectedResults"}:
            # A legacy text round trip can split a single numbered paragraph.
            # Convert only the section submitted by the caller.
            content = dict(case.content_json)
            if "preconditions" in body:
                content["preconditions"] = from_legacy(body["preconditions"])["preconditions"]
            if body.keys() & {"steps", "expected_results", "expectedResults"}:
                previous = legacy_fields(content)
                content["steps"] = from_legacy(
                    steps=body.get("steps", previous["steps"]),
                    expected_results=body.get(
                        "expected_results",
                        body.get("expectedResults", previous["expected_results"]),
                    ),
                )["steps"]
            case.content_json = content
        apply_patch(case, body, {"module", "title", "priority", "case_type", "order_no"})
        await self.repository.commit()
        await self.repository.refresh(case)
        return (await self._views([case], FunctionCaseResponse))[0]

    async def batch_set_invalidated(
        self, user_id: str, project_id: str, case_ids: Sequence[str], invalidated: bool
    ) -> dict:
        return await batch_set_invalidated(
            self.repository,
            self.repository.session,
            user_id,
            project_id,
            case_ids,
            invalidated,
        )

    async def batch_delete(self, user_id: str, suite_id: str, case_ids: builtins.list[str]) -> dict:
        await self.access.get_accessible_suite(user_id, suite_id, action="write")
        rows = await self.repository.list_cases_by_ids(case_ids)
        by_id = {case.case_id: case for case in rows}
        cases = []
        for case_id in case_ids:
            case = by_id.get(case_id)
            if case is None or case.suite_id != suite_id:
                raise ErrNotFound()
            cases.append(case)
        try:
            for case in cases:
                await self.deletion.delete(self.repository.session, case)
            await self.repository.commit()
        except Exception:
            await self.repository.rollback()
            raise
        return {"deletedIds": case_ids, "deletedCount": len(case_ids)}

    async def delete(self, user_id: str, case_id: str) -> dict:
        case = await self.access.get_accessible_entity(user_id, case_id, action="write")
        await self.deletion.delete(self.repository.session, case)
        await self.repository.commit()
        return {}
