from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import defer

from testing_agent.domain.function_case_export import FunctionCaseExportReference
from testing_agent.domain.function_case_query import FunctionCaseQuery
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.function_test_suite import FunctionTestSuite
from testing_agent.models.project import Project
from testing_agent.models.requirement import Requirement
from testing_agent.models.resource_binding import ResourceBinding
from testing_agent.models.sprint import Sprint
from testing_agent.repositories.base import ResourceRepository


class FunctionTestCaseRepository(ResourceRepository):
    model = FunctionTestCase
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

    async def get_suite(self, suite_id: str) -> FunctionTestSuite | None:
        return await self.session.scalar(
            select(FunctionTestSuite).where(
                FunctionTestSuite.suite_id == suite_id,
            )
        )

    async def list_suites_by_ids(self, suite_ids: list[str]) -> list[FunctionTestSuite]:
        return list(
            (
                await self.session.scalars(
                    select(FunctionTestSuite).where(
                        FunctionTestSuite.suite_id.in_(suite_ids),
                    )
                )
            ).all()
        )

    async def get_case(self, case_id: str) -> FunctionTestCase | None:
        return await self.session.scalar(
            select(FunctionTestCase).where(
                FunctionTestCase.case_id == case_id,
            )
        )

    async def export_references(
        self, suite_id: str, case_ids: list[str] | None = None
    ) -> list[FunctionCaseExportReference]:
        """Freeze ordering/identity without retaining any case bodies."""
        if case_ids is None:
            query = select(
                FunctionTestCase.case_id, FunctionTestCase.suite_id, FunctionTestCase.title
            )
            rows = await self.session.execute(
                query.where(FunctionTestCase.suite_id == suite_id).order_by(
                    FunctionTestCase.order_no, FunctionTestCase.id
                )
            )
            return [FunctionCaseExportReference(*row) for row in rows]
        return await self.export_references_by_ids(case_ids)

    async def export_references_by_ids(
        self, case_ids: list[str]
    ) -> list[FunctionCaseExportReference]:
        """Load selected references across suites without retaining case bodies."""
        query = select(FunctionTestCase.case_id, FunctionTestCase.suite_id, FunctionTestCase.title)
        references: list[FunctionCaseExportReference] = []
        for offset in range(0, len(case_ids), 500):
            rows = await self.session.execute(
                query.where(FunctionTestCase.case_id.in_(case_ids[offset : offset + 500]))
            )
            references.extend(FunctionCaseExportReference(*row) for row in rows)
        return references

    async def suite_project_ids(self, suite_ids: list[str]) -> dict[str, str]:
        """Map suites to owning projects in bounded batches for cross-suite validation."""
        projects: dict[str, str] = {}
        for offset in range(0, len(suite_ids), 500):
            rows = await self.session.execute(
                select(FunctionTestSuite.suite_id, Sprint.project_id)
                .join(Requirement, Requirement.requirement_id == FunctionTestSuite.requirement_id)
                .join(Sprint, Sprint.sprint_id == Requirement.sprint_id)
                .where(FunctionTestSuite.suite_id.in_(suite_ids[offset : offset + 500]))
            )
            projects.update({suite_id: project_id for suite_id, project_id in rows})
        return projects

    async def list_cases_by_ids(self, case_ids: list[str]) -> list[FunctionTestCase]:
        """Bound SQL parameter counts while loading complete selected export content."""
        result: list[FunctionTestCase] = []
        for offset in range(0, len(case_ids), 500):
            result.extend(
                await self.session.scalars(
                    select(FunctionTestCase)
                    .where(FunctionTestCase.case_id.in_(case_ids[offset : offset + 500]))
                    .execution_options(populate_existing=True)
                )
            )
        return result

    async def list_by_suite(
        self, suite_id: str, *, invalidated: bool | None = None
    ) -> list[FunctionTestCase]:
        conditions = [FunctionTestCase.suite_id == suite_id]
        if invalidated is True:
            conditions.append(FunctionTestCase.invalidated_at.is_not(None))
        elif invalidated is False:
            conditions.append(FunctionTestCase.invalidated_at.is_(None))
        return list(
            (
                await self.session.scalars(
                    select(FunctionTestCase).where(*conditions).order_by(FunctionTestCase.order_no)
                )
            ).all()
        )

    async def list_active_for_historical_requirements(
        self, project_id: str, requirement_ids: set[str]
    ) -> list[tuple[FunctionTestCase, str]]:
        """Read effective cases from the exact linked requirements inside the project."""
        if not requirement_ids:
            return []
        rows = await self.session.execute(
            select(FunctionTestCase, FunctionTestSuite.requirement_id)
            .join(FunctionTestSuite, FunctionTestSuite.suite_id == FunctionTestCase.suite_id)
            .join(Requirement, Requirement.requirement_id == FunctionTestSuite.requirement_id)
            .join(Sprint, Sprint.sprint_id == Requirement.sprint_id)
            .where(
                Sprint.project_id == project_id,
                Requirement.requirement_id.in_(requirement_ids),
                FunctionTestCase.invalidated_at.is_(None),
            )
            .order_by(FunctionTestCase.suite_id, FunctionTestCase.order_no, FunctionTestCase.id)
        )
        return [(case, requirement_id) for case, requirement_id in rows]

    async def list_by_project(self, query: FunctionCaseQuery) -> tuple[list[FunctionTestCase], int]:
        """按用例库检索条件取一页用例，并把所属测试集 / 需求 / 迭代挂到用例上供响应复用。"""
        conditions = [Sprint.project_id == query.project_id]
        if query.sprint_id:
            conditions.append(Requirement.sprint_id == query.sprint_id)
        if query.requirement_id:
            conditions.append(FunctionTestSuite.requirement_id == query.requirement_id)
        if query.suite_id:
            conditions.append(FunctionTestCase.suite_id == query.suite_id)
        if query.module:
            conditions.append(FunctionTestCase.module == query.module)
        if query.priority:
            # 历史导入使用数字，新建用例使用 P 前缀；同一档位必须一起筛选、计数。
            priority = query.priority.upper()
            level = priority[1:] if priority.startswith("P") else priority
            values = [level, f"P{level}"] if level in {"0", "1", "2", "3"} else [query.priority]
            conditions.append(FunctionTestCase.priority.in_(values))
        if query.case_type:
            conditions.append(FunctionTestCase.case_type == query.case_type)
        if query.invalidated is True:
            conditions.append(FunctionTestCase.invalidated_at.is_not(None))
        elif query.invalidated is False:
            conditions.append(FunctionTestCase.invalidated_at.is_(None))
        if query.keyword:
            pattern = f"%{query.keyword}%"
            conditions.append(
                or_(
                    FunctionTestCase.title.like(pattern),
                    FunctionTestCase.module.like(pattern),
                )
            )

        statement = (
            select(FunctionTestCase, FunctionTestSuite, Requirement, Sprint)
            .join(FunctionTestSuite, FunctionTestSuite.suite_id == FunctionTestCase.suite_id)
            .join(Requirement, Requirement.requirement_id == FunctionTestSuite.requirement_id)
            .join(Sprint, Sprint.sprint_id == Requirement.sprint_id)
            .options(defer(Requirement.document_content, raiseload=True))
            .where(*conditions)
        )
        total = await self.session.scalar(select(func.count()).select_from(statement.subquery()))
        rows = (
            await self.session.execute(
                statement.order_by(
                    FunctionTestCase.updated_at.desc(),
                    FunctionTestCase.id.desc(),
                )
                .limit(query.limit)
                .offset(query.offset)
            )
        ).all()
        cases = []
        for case, suite, requirement, sprint in rows:
            case.suite_name = suite.name
            case.requirement_id = requirement.requirement_id
            case.requirement_name = requirement.name
            case.sprint_id = sprint.sprint_id
            case.sprint_name = sprint.name
            cases.append(case)
        return cases, int(total or 0)

    async def list_project_cases_by_ids(
        self, project_id: str, case_ids: list[str]
    ) -> list[FunctionTestCase]:
        """按项目范围加载选中用例并锁定状态列，供批量失效/恢复正常事务使用。"""
        cases: list[FunctionTestCase] = []
        for offset in range(0, len(case_ids), 500):
            cases.extend(
                (
                    await self.session.scalars(
                        select(FunctionTestCase)
                        .join(
                            FunctionTestSuite,
                            FunctionTestSuite.suite_id == FunctionTestCase.suite_id,
                        )
                        .join(
                            Requirement,
                            Requirement.requirement_id == FunctionTestSuite.requirement_id,
                        )
                        .join(Sprint, Sprint.sprint_id == Requirement.sprint_id)
                        .where(
                            Sprint.project_id == project_id,
                            FunctionTestCase.case_id.in_(case_ids[offset : offset + 500]),
                        )
                        .with_for_update()
                        .execution_options(populate_existing=True)
                    )
                ).all()
            )
        return cases

    async def get_active_binding(
        self,
        resource_type: str,
        resource_id: str,
    ) -> ResourceBinding | None:
        return await self.session.scalar(
            select(ResourceBinding)
            .where(
                ResourceBinding.local_resource_type == resource_type,
                ResourceBinding.local_resource_id == resource_id,
                ResourceBinding.status == "active",
                ResourceBinding.provider == "zentao",
            )
            .order_by(ResourceBinding.id.asc())
            .limit(1)
        )

    def add(self, case: FunctionTestCase) -> None:
        self.session.add(case)

    async def refresh(self, case: FunctionTestCase) -> None:
        await self.session.refresh(case)
