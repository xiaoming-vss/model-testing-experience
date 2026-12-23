from __future__ import annotations

from typing import Any

from sqlalchemy.exc import IntegrityError

from testing_agent.core.errors import (
    ErrBadRequest,
    ErrNotFound,
    ErrUiTestSuiteNameAlreadyUse,
)
from testing_agent.core.sid import new_id
from testing_agent.models import UiTestSuiteItem
from testing_agent.models.ui_test_suite import UiTestSuite
from testing_agent.repositories.ui_test_case import UiTestCaseRepository
from testing_agent.repositories.ui_test_suite import UiTestSuiteRepository
from testing_agent.schemas.ui_test_suite import (
    UiSuiteRequest,
    UiSuiteResponse,
)
from testing_agent.services.common import apply_patch, dump, list_payload
from testing_agent.services.project_access import (
    ProjectAction,
    lock_project_access,
    require_project_id,
)
from testing_agent.services.resource_deletion import ResourceDeletion, SqlResourceDeletion


class UiTestSuiteService:
    def __init__(
        self, repository: UiTestSuiteRepository, *, deletion: ResourceDeletion | None = None
    ) -> None:
        self.deletion = deletion or SqlResourceDeletion()
        self.repository = repository

    async def get_accessible_entity(
        self, user_id: str, suite_id: str, *, action: ProjectAction = "read"
    ) -> UiTestSuite:
        suite = await self.repository.get_suite(suite_id)
        if suite is None:
            raise ErrNotFound()
        if action == "write":
            await lock_project_access(self.repository.session, user_id, suite.project_id, action)
            suite = await self.repository.lock_suite(suite_id)
            if suite is None:
                raise ErrNotFound()
        else:
            await require_project_id(self.repository.session, user_id, suite.project_id, action)
        return suite

    async def create_in_project(self, user_id: str, project_id: str, body: UiSuiteRequest) -> dict:
        await require_project_id(self.repository.session, user_id, project_id, action="write")
        payload = body.model_dump()
        suite = UiTestSuite(
            suite_id=new_id(),
            project_id=project_id,
            **payload,
        )
        self.repository.add(suite)
        try:
            await self.repository.commit()
        except IntegrityError as exc:
            await self.repository.rollback()
            if _is_project_name_conflict(exc):
                raise ErrUiTestSuiteNameAlreadyUse() from exc
            raise
        await self.repository.refresh(suite)
        return dump(UiSuiteResponse, suite)

    async def list_by_project(self, user_id: str, project_id: str) -> dict[str, Any]:
        await require_project_id(self.repository.session, user_id, project_id, action="read")
        rows = await self.repository.list_by_project(project_id)
        counts = await self.repository.counts([row.suite_id for row in rows])
        return list_payload(
            [
                {**dump(UiSuiteResponse, row), "itemCount": counts.get(row.suite_id, 0)}
                for row in rows
            ]
        )

    async def get(self, user_id: str, suite_id: str) -> dict:
        suite = await self.get_accessible_entity(user_id, suite_id)
        counts = await self.repository.counts([suite_id])
        return {**dump(UiSuiteResponse, suite), "itemCount": counts.get(suite_id, 0)}

    async def update(self, user_id: str, suite_id: str, body: dict[str, Any]) -> dict:
        suite = await self.get_accessible_entity(user_id, suite_id, action="write")
        apply_patch(
            suite,
            body,
            {
                "name",
                "description",
                "headless",
                "slow_mo_ms",
                "viewport_width",
                "viewport_height",
                "default_step_timeout_ms",
                "screenshot_policy",
            },
            nullable=frozenset(
                {
                    "headless",
                    "slow_mo_ms",
                    "viewport_width",
                    "viewport_height",
                    "default_step_timeout_ms",
                }
            ),
        )
        try:
            await self.repository.commit()
        except IntegrityError as exc:
            await self.repository.rollback()
            if _is_project_name_conflict(exc):
                raise ErrUiTestSuiteNameAlreadyUse() from exc
            raise
        await self.repository.refresh(suite)
        return await self.get(user_id, suite_id)

    async def delete(self, user_id: str, suite_id: str) -> dict:
        suite = await self.get_accessible_entity(user_id, suite_id, action="write")
        await self.deletion.delete(self.repository.session, suite)
        await self.repository.commit()
        return {}

    async def items(self, user_id: str, suite_id: str) -> dict:
        await self.get_accessible_entity(user_id, suite_id)
        items = await self.repository.items(suite_id)
        cases = await UiTestCaseRepository(self.repository.session).views(
            [item.case_id for item in items]
        )
        return list_payload(
            [
                dict(
                    **data,
                    item_id=item.item_id,
                    suite_id=suite_id,
                    case_name=data["name"],
                    enabled=item.enabled,
                    order_no=item.order_no,
                )
                for item, data in zip(items, cases, strict=True)
            ]
        )

    async def add_items(self, user_id: str, suite_id: str, case_ids: list[str]) -> dict:
        suite = await self.get_accessible_entity(user_id, suite_id, action="write")
        cases = await UiTestCaseRepository(self.repository.session).list_project_cases_by_ids(
            suite.project_id, case_ids
        )
        if len(cases) != len(set(case_ids)):
            raise ErrNotFound()
        added = await append_suite_items(self.repository, suite_id, case_ids)
        await self.repository.commit()
        return dict(
            added_count=added,
            skipped_count=len(case_ids) - added,
            items=(await self.items(user_id, suite_id))["items"],
        )

    async def edit_items(
        self,
        user_id: str,
        suite_id: str,
        *,
        item_id: str | None = None,
        enabled: bool | None = None,
        item_ids: list[str] | None = None,
    ) -> dict:
        await self.get_accessible_entity(user_id, suite_id, action="write")
        items = {row.item_id: row for row in await self.repository.items(suite_id, lock=True)}
        if item_ids is not None:
            if len(item_ids) != len(items) or set(item_ids) != items.keys():
                raise ErrBadRequest()
            ordered = [items[key] for key in item_ids]
        elif item_id is None or item_id not in items:
            raise ErrNotFound()
        elif enabled is not None:
            items[item_id].enabled = enabled
            await self.repository.commit()
            return next(
                row
                for row in (await self.items(user_id, suite_id))["items"]
                if row["item_id"] == item_id
            )
        else:
            await self.repository.remove(items.pop(item_id))
            ordered = list(items.values())
        for index, item in enumerate(ordered, 1):
            item.order_no = index
        await self.repository.commit()
        if item_ids is None:
            return {}
        return {"items": (await self.items(user_id, suite_id))["items"]}


async def append_suite_items(
    repository: UiTestSuiteRepository, suite_id: str, case_ids: list[str]
) -> int:
    """调用者已锁定同项目测试集，追加时保留已有顺序与启停状态。"""
    items = await repository.items(suite_id, lock=True)
    existing = {item.case_id for item in items}
    order = items[-1].order_no if items else 0
    added = 0
    for case_id in dict.fromkeys(case_ids):
        if case_id not in existing:
            added += 1
            repository.add(
                UiTestSuiteItem(
                    item_id=new_id(), suite_id=suite_id, case_id=case_id, order_no=order + added
                )
            )
    return added


def _is_project_name_conflict(exc: IntegrityError) -> bool:
    detail = str(exc.orig)
    return "uk_ui_suite_project_name" in detail or (
        "UNIQUE constraint failed: ui_test_suites.project_id, ui_test_suites.name" in detail
    )
