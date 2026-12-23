from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import Any

from sqlalchemy import case, func, or_, select

from testing_agent.domain.ui_coverage import review_reason
from testing_agent.models import (
    FunctionTestCase,
    FunctionTestSuite,
    SoftwareRepository,
    UiCaseFunctionLink,
    UiTestSuiteItem,
)
from testing_agent.models.project import Project
from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint import Sprint
from testing_agent.models.ui_test_case import UiTestCase
from testing_agent.models.ui_test_suite import UiTestSuite
from testing_agent.repositories.base import ResourceRepository
from testing_agent.repositories.ui_coverage import coverage_fields


class UiTestCaseRepository(ResourceRepository):
    model = UiTestCase
    id_column = "case_id"

    async def get_requirement(self, requirement_id: str) -> Requirement | None:
        return await self.session.scalar(
            select(Requirement).where(
                Requirement.requirement_id == requirement_id,
            )
        )

    async def get_sprint(self, sprint_id: str) -> Sprint | None:
        return await self.session.scalar(select(Sprint).where(Sprint.sprint_id == sprint_id))

    async def get_project(self, project_id: str) -> Project | None:
        return await self.session.scalar(select(Project).where(Project.project_id == project_id))

    async def get_case(self, case_id: str, *, lock: bool = False) -> UiTestCase | None:
        stmt = select(UiTestCase).where(UiTestCase.case_id == case_id)
        if lock:
            stmt = stmt.with_for_update().execution_options(populate_existing=True)
        return await self.session.scalar(stmt)

    async def list_project_cases_by_ids(
        self, project_id: str, case_ids: Sequence[str]
    ) -> list[UiTestCase]:
        return list(
            await self.session.scalars(
                select(UiTestCase)
                .where(UiTestCase.project_id == project_id, UiTestCase.case_id.in_(case_ids))
                .order_by(UiTestCase.id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    async def validate_repository(self, project_id: str, repository_id: str) -> bool:
        return bool(
            await self.session.scalar(
                select(SoftwareRepository.id).where(
                    SoftwareRepository.project_id == project_id,
                    SoftwareRepository.software_repository_id == repository_id,
                )
            )
        )

    async def functions(self, project_id: str, ids: Sequence[str]) -> dict[str, FunctionTestCase]:
        rows = await self.session.scalars(
            select(FunctionTestCase)
            .join(FunctionTestSuite)
            .join(Requirement)
            .join(Sprint)
            .where(Sprint.project_id == project_id, FunctionTestCase.case_id.in_(ids))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return {row.case_id: row for row in rows}

    async def links(self, ids: Sequence[str]) -> list[UiCaseFunctionLink]:
        return list(
            await self.session.scalars(
                select(UiCaseFunctionLink)
                .where(UiCaseFunctionLink.ui_case_id.in_(ids))
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )

    async def link_views(self, ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
        result: dict[str, list[dict[str, Any]]] = defaultdict(list)
        rows = await self.session.execute(
            select(
                UiCaseFunctionLink, FunctionTestCase, Requirement.requirement_id, Requirement.name
            )
            .select_from(UiCaseFunctionLink)
            .join(FunctionTestCase)
            .join(FunctionTestSuite)
            .join(Requirement)
            .where(UiCaseFunctionLink.ui_case_id.in_(ids))
            .order_by(UiCaseFunctionLink.id)
        )
        for link, fc, req, name in rows:
            result[link.ui_case_id].append(
                dict(
                    **coverage_fields(link, fc),
                    function_case_id=fc.case_id,
                    function_case_title=fc.title,
                    function_case_module=fc.module,
                    requirement_id=req,
                    requirement_name=name,
                    function_case_invalidated=fc.invalidated_at is not None,
                    reviewed_at=link.reviewed_at,
                    created_at=link.created_at,
                    updated_at=link.updated_at,
                )
            )
        return result

    async def review_ids(self, project_id: str) -> set[str]:
        rows = await self.session.execute(
            select(
                UiCaseFunctionLink.ui_case_id,
                UiCaseFunctionLink.synced_function_hash,
                FunctionTestCase,
            )
            .join(FunctionTestCase)
            .where(UiCaseFunctionLink.project_id == project_id)
        )
        return {key for key, baseline, fc in rows if review_reason(fc, baseline)}

    async def summary(self, project_id: str) -> dict[str, Any]:
        bound = (
            select(UiCaseFunctionLink.id)
            .where(UiCaseFunctionLink.ui_case_id == UiTestCase.case_id)
            .exists()
        )
        rows = (
            await self.session.execute(
                select(
                    UiTestCase.module,
                    func.count(),
                    func.count(UiTestCase.invalidated_at),
                    func.sum(case((bound, 0), else_=1)),
                )
                .where(UiTestCase.project_id == project_id)
                .group_by(UiTestCase.module)
                .order_by(UiTestCase.module)
            )
        ).all()
        return dict(
            total=sum(x[1] for x in rows),
            unbound_count=sum(x[3] for x in rows),
            invalidated_count=sum(x[2] for x in rows),
            needs_review_count=len(await self.review_ids(project_id)),
            modules=[dict(name=x[0], count=x[1]) for x in rows],
        )

    async def page(
        self,
        project_id: str,
        *,
        page: int,
        page_size: int,
        software_repository_id: str | None,
        requirement_id: str | None,
        module: str | None,
        binding_status: str,
        invalidated: bool | None,
        keyword: str,
    ) -> dict[str, Any]:
        conditions = [UiTestCase.project_id == project_id]
        if software_repository_id:
            conditions.append(UiTestCase.software_repository_id == software_repository_id)
        if requirement_id:
            conditions.append(UiTestCase.requirement_id == requirement_id)
        if module is not None:
            conditions.append(UiTestCase.module == module)
        if invalidated is not None:
            conditions.append(
                UiTestCase.invalidated_at.is_not(None)
                if invalidated
                else UiTestCase.invalidated_at.is_(None)
            )
        if keyword:
            conditions.append(
                or_(
                    UiTestCase.name.contains(keyword, autoescape=True),
                    UiTestCase.module.contains(keyword, autoescape=True),
                )
            )
        if binding_status == "needs_review":
            conditions.append(UiTestCase.case_id.in_(await self.review_ids(project_id)))
        elif binding_status != "all":
            bound = (
                select(UiCaseFunctionLink.id)
                .where(UiCaseFunctionLink.ui_case_id == UiTestCase.case_id)
                .exists()
            )
            conditions.append(bound if binding_status == "bound" else ~bound)
        total = await self.session.scalar(
            select(func.count()).select_from(UiTestCase).where(*conditions)
        )
        ids = list(
            await self.session.scalars(
                select(UiTestCase.case_id)
                .where(*conditions)
                .order_by(UiTestCase.updated_at.desc(), UiTestCase.id.desc())
                .limit(page_size)
                .offset((page - 1) * page_size)
            )
        )
        return dict(items=await self.views(ids), total=total, page=page, page_size=page_size)

    async def views(self, ids: Sequence[str], *, detail: bool = False) -> list[dict[str, Any]]:
        if not ids:
            return []
        links = await self.link_views(ids)
        counts = dict(
            (
                await self.session.execute(
                    select(UiTestSuiteItem.case_id, func.count())
                    .where(UiTestSuiteItem.case_id.in_(ids))
                    .group_by(UiTestSuiteItem.case_id)
                )
            )
            .tuples()
            .all()
        )
        stmt = (
            select(
                UiTestCase.case_id,
                UiTestCase.project_id,
                UiTestCase.module,
                UiTestCase.name,
                UiTestCase.software_repository_id,
                SoftwareRepository.name.label("software_repository_name"),
                UiTestCase.requirement_id,
                Requirement.name.label("requirement_name"),
                UiTestCase.created_at,
                UiTestCase.updated_at,
                UiTestCase.invalidated_at,
                func.json_array_length(UiTestCase.steps_json).label("step_count")
                if self.session.get_bind().dialect.name == "sqlite"
                else func.json_length(UiTestCase.steps_json).label("step_count"),
            )
            .select_from(UiTestCase)
            .outerjoin(SoftwareRepository)
            .outerjoin(Requirement)
            .where(UiTestCase.case_id.in_(ids))
        )
        if detail:
            stmt = stmt.add_columns(UiTestCase.steps_json)
        result = {}
        for row in (await self.session.execute(stmt)).mappings():
            key = row["case_id"]
            data = dict(row)
            data.update(
                software_repository_name=row["software_repository_name"] or "",
                requirement_name=row["requirement_name"] or "",
                function_links=links[key],
                suite_ref_count=counts.get(key, 0),
            )
            if detail:
                refs = await self.session.execute(
                    select(
                        UiTestSuiteItem.item_id,
                        UiTestSuiteItem.suite_id,
                        UiTestSuite.name.label("suite_name"),
                        UiTestSuiteItem.order_no,
                        UiTestSuiteItem.enabled,
                    )
                    .join(UiTestSuite)
                    .where(UiTestSuiteItem.case_id == key)
                    .order_by(UiTestSuiteItem.id)
                )
                data["suite_refs"] = refs.mappings().all()
            result[key] = data
        return [result[key] for key in ids if key in result]
