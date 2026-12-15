from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import load_only

from testing_agent.models.api_case import ApiCase
from testing_agent.models.api_case_run import ApiCaseRun
from testing_agent.models.api_collection import ApiCollection
from testing_agent.models.api_collection_run import ApiCollectionRun, ApiCollectionRunItem
from testing_agent.models.api_environment import ApiEnvironment
from testing_agent.models.project import Project
from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint import Sprint
from testing_agent.models.worker_task import WorkerTask
from testing_agent.repositories.api_case import lock_api_cases_for_read
from testing_agent.repositories.base import BaseRepository

API_COLLECTION_RUN_SUMMARY_COLUMNS = (
    ApiCollectionRun.collection_run_id,
    ApiCollectionRun.collection_id,
    ApiCollectionRun.project_id,
    ApiCollectionRun.requirement_id,
    ApiCollectionRun.requirement_name,
    ApiCollectionRun.sprint_id,
    ApiCollectionRun.sprint_name,
    ApiCollectionRun.environment_id,
    ApiCollectionRun.trigger_user_id,
    ApiCollectionRun.trigger_type,
    ApiCollectionRun.status,
    ApiCollectionRun.total_count,
    ApiCollectionRun.success_count,
    ApiCollectionRun.failed_count,
    ApiCollectionRun.error_count,
    ApiCollectionRun.skipped_count,
    ApiCollectionRun.runtime_vars_json,
    ApiCollectionRun.error_message,
    ApiCollectionRun.started_at,
    ApiCollectionRun.finished_at,
    ApiCollectionRun.duration_ms,
    ApiCollectionRun.created_at,
    ApiCollectionRun.updated_at,
)


class ApiCollectionRunRepository(BaseRepository):
    async def get_collection(
        self, collection_id: str, *, lock_for_run: bool = False
    ) -> ApiCollection | None:
        query = select(ApiCollection).where(ApiCollection.collection_id == collection_id)
        if lock_for_run:
            query = query.with_for_update(read=True).execution_options(populate_existing=True)
        return await self.session.scalar(query)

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

    async def get_environment(self, environment_id: str) -> ApiEnvironment | None:
        return await self.session.scalar(
            select(ApiEnvironment)
            .where(
                ApiEnvironment.environment_id == environment_id,
            )
            # Snapshot readers may run concurrently while environment writers wait.
            .with_for_update(read=True)
        )

    async def list_cases(self, collection_id: str) -> list[ApiCase]:
        ids = list(
            await self.session.scalars(
                select(ApiCase.case_id).where(ApiCase.collection_id == collection_id)
            )
        )
        return sorted(
            await lock_api_cases_for_read(self.session, ids),
            key=lambda case: (case.order_no, case.id),
        )

    async def page_runs(
        self, collection_id: str, page: int, page_size: int
    ) -> tuple[list[ApiCollectionRun], int]:
        criteria = ApiCollectionRun.collection_id == collection_id
        total = await self.session.scalar(
            select(func.count()).select_from(ApiCollectionRun).where(criteria)
        )
        rows = list(
            (
                await self.session.scalars(
                    select(ApiCollectionRun)
                    .options(load_only(*API_COLLECTION_RUN_SUMMARY_COLUMNS))
                    .where(criteria)
                    .order_by(ApiCollectionRun.created_at.desc(), ApiCollectionRun.id.desc())
                    .offset((page - 1) * page_size)
                    .limit(page_size)
                )
            ).all()
        )
        return rows, total or 0

    async def get_run(self, collection_run_id: str) -> ApiCollectionRun | None:
        return await self.session.scalar(
            select(ApiCollectionRun).where(ApiCollectionRun.collection_run_id == collection_run_id)
        )

    async def list_items(self, collection_run_id: str) -> list[ApiCollectionRunItem]:
        return list(
            (
                await self.session.scalars(
                    select(ApiCollectionRunItem)
                    .where(ApiCollectionRunItem.collection_run_id == collection_run_id)
                    .order_by(ApiCollectionRunItem.order_no)
                )
            ).all()
        )

    async def get_case(self, case_id: str) -> ApiCase | None:
        return await self.session.scalar(select(ApiCase).where(ApiCase.case_id == case_id))

    async def get_case_run(self, run_id: str) -> ApiCaseRun | None:
        return await self.session.scalar(select(ApiCaseRun).where(ApiCaseRun.run_id == run_id))

    async def legacy_snapshot_cases(
        self, collection_id: str, case_ids: list[str], *, include_request: bool = False
    ) -> dict[str, ApiCase]:
        if not case_ids:
            return {}
        query = select(ApiCase).where(
            ApiCase.collection_id == collection_id,
            ApiCase.case_id.in_(case_ids),
        )
        if not include_request:
            query = query.options(
                load_only(ApiCase.case_id, ApiCase.name, ApiCase.enabled, raiseload=True)
            )
        rows = await self.session.scalars(query.execution_options(populate_existing=True))
        return {row.case_id: row for row in rows}

    async def report_cases(self, case_ids: list[str]) -> dict[str, ApiCase]:
        result = {}
        for offset in range(0, len(case_ids), 500):
            rows = await self.session.scalars(
                select(ApiCase)
                .options(load_only(ApiCase.case_id, ApiCase.name, raiseload=True))
                .where(ApiCase.case_id.in_(case_ids[offset : offset + 500]))
            )
            result.update({row.case_id: row for row in rows})
        return result

    async def report_case_runs(self, run_ids: list[str]) -> dict[str, ApiCaseRun]:
        result = {}
        for offset in range(0, len(run_ids), 500):
            rows = await self.session.scalars(
                select(ApiCaseRun)
                .options(
                    load_only(
                        ApiCaseRun.run_id,
                        ApiCaseRun.request_snapshot_json,
                        ApiCaseRun.response_snapshot_json,
                        ApiCaseRun.details_archived,
                        ApiCaseRun.runtime_vars_json,
                        ApiCaseRun.extract_results_json,
                        ApiCaseRun.assert_results_json,
                        raiseload=True,
                    )
                )
                .where(ApiCaseRun.run_id.in_(run_ids[offset : offset + 500]))
            )
            result.update({row.run_id: row for row in rows})
        return result

    def add_all(self, rows: list[ApiCollectionRun | WorkerTask | ApiCollectionRunItem]) -> None:
        self.session.add_all(rows)

    def add(self, row: ApiCollectionRunItem) -> None:
        self.session.add(row)

    async def refresh(self, row: object) -> None:
        await self.session.refresh(row)
