from __future__ import annotations

import builtins
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.exc import IntegrityError

from testing_agent.core.enums import TEST_ORDER_ENTRY_TERMINAL_STATUSES, TestOrderEntryStatus
from testing_agent.core.errors import (
    ErrBadRequest,
    ErrFunctionTestCaseInvalidated,
    ErrFunctionTestCaseNotFound,
    ErrNotFound,
    ErrTestOrderAssigneeInvalid,
    ErrTestOrderCaseMismatch,
    ErrTestOrderEntryAssigneeLocked,
    ErrTestOrderEntryDuplicate,
    ErrTestOrderEntryNotFound,
    dynamic_error,
)
from testing_agent.core.sid import new_id
from testing_agent.domain.function_case_content import CaseContent
from testing_agent.domain.test_order_query import EntryQuery
from testing_agent.models.test_order import TestOrder
from testing_agent.models.test_order_entry import TestOrderEntry
from testing_agent.repositories.test_order_entry import FUNCTION_CASE_TYPE, TestOrderEntryRepository
from testing_agent.repositories.test_order_reads import STATUSES, TestOrderReadRepository
from testing_agent.schemas.test_order import TestOrderEntryResponse, TestOrderEntrySummary
from testing_agent.services.common import apply_patch, dump, list_payload
from testing_agent.services.project_access import ProjectAction
from testing_agent.services.resource_deletion import ResourceDeletion, SqlResourceDeletion
from testing_agent.services.test_order import TestOrderService

EMPTY_CASE_CONTENT: dict[str, Any] = {"preconditions": [], "steps": []}


class TestOrderEntryService:
    def __init__(
        self,
        repository: TestOrderEntryRepository,
        test_order_service: TestOrderService,
        *,
        deletion: ResourceDeletion | None = None,
    ) -> None:
        self.deletion = deletion or SqlResourceDeletion()
        self.repository = repository
        self.orders = test_order_service

    async def ensure_order_access(
        self, user_id: str, order_id: str, *, action: ProjectAction = "read"
    ) -> TestOrder:
        order = await self.repository.get_test_order(order_id)
        if order is None:
            raise ErrNotFound()
        await self.orders.ensure_sprint_access(user_id, order.sprint_id, action=action)
        return order

    async def add_cases(self, user_id: str, order_id: str, case_ids: list[str]) -> dict:
        """把用例库里的用例加入测试单：快照加入时的内容，已存在的跳过。"""
        order = await self.ensure_order_access(user_id, order_id, action="write")
        rows = await self.repository.list_function_cases_with_scope(case_ids)
        cases: dict[str, Any] = {}
        for case, _suite, _requirement, sprint in rows:
            if sprint.project_id != order.project_id:
                raise ErrTestOrderCaseMismatch()
            cases[case.case_id] = case
        if any(case_id not in cases for case_id in case_ids):
            raise ErrFunctionTestCaseNotFound()
        invalid_case_ids = [
            case_id for case_id in case_ids if cases[case_id].invalidated_at is not None
        ]
        if invalid_case_ids:
            raise dynamic_error(
                ErrFunctionTestCaseInvalidated,
                f"{len(invalid_case_ids)} 条用例已失效，不能加入测试单",
                {"invalidCaseIds": invalid_case_ids},
            )

        existing = await self.repository.list_existing_case_ids(order_id)
        order_no = await self.repository.next_order_no(order_id)
        created: list[TestOrderEntry] = []
        skipped = 0
        for case_id in case_ids:
            if case_id in existing:
                skipped += 1
                continue
            case = cases[case_id]
            snapshot = CaseContent.model_validate(case.content_json or EMPTY_CASE_CONTENT)
            created.append(
                TestOrderEntry(
                    entry_id=new_id(),
                    order_id=order_id,
                    case_type=FUNCTION_CASE_TYPE,
                    case_id=case_id,
                    order_no=order_no,
                    snapshot_json=snapshot.model_dump(),
                    status=TestOrderEntryStatus.PENDING.value,
                )
            )
            order_no += 1
            existing.add(case_id)
        if created:
            self.repository.add_all(created)
            try:
                await self.repository.commit()
            except IntegrityError as exc:
                await self.repository.rollback()
                raise ErrTestOrderEntryDuplicate() from exc
        return {"addedCount": len(created), "skippedCount": skipped}

    async def update(
        self, user_id: str, order_id: str, entry_id: str, body: dict[str, Any]
    ) -> dict:
        """即时保存一条执行结果；已分配的条目只有该执行人（或项目所有者）能改。"""
        _project, role = await self.orders.lock_execution_access(
            user_id, order_id, action="execute"
        )
        entries = await self.repository.lock_by_ids(order_id, [entry_id])
        if not entries:
            raise ErrTestOrderEntryNotFound()
        entry = entries[0]
        if entry.assignee_user_id and entry.assignee_user_id != user_id and role != "owner":
            raise ErrTestOrderEntryAssigneeLocked()

        patch = dict(body)
        if "status" in patch and patch["status"] is None:
            raise ErrBadRequest()
        text_fields = {
            "actualResults": "actual_results",
            "failureReason": "failure_reason",
            "blockReason": "block_reason",
            "zentaoBugId": "zentao_bug_id",
        }
        for field in text_fields:
            if isinstance(patch.get(field), str):
                patch[field] = patch[field].strip()
        apply_patch(entry, patch, set(text_fields.values()))

        if "status" in patch:
            status = str(patch["status"]).strip()
            if status not in TestOrderEntryStatus.values():
                raise ErrBadRequest()
            entry.status = status

            if status in TEST_ORDER_ENTRY_TERMINAL_STATUSES:
                entry.executor_user_id = user_id
                entry.executed_at = datetime.now(UTC)
            else:
                entry.executor_user_id = ""
                entry.executed_at = None
        await self.repository.commit()
        return dump(TestOrderEntryResponse, entry)

    async def batch_mark_passed(self, user_id: str, order_id: str, entry_ids: list[str]) -> dict:
        """批量标记通过：只对未执行的条目生效，按整条用例记录判定。"""
        _project, role = await self.orders.lock_execution_access(
            user_id, order_id, action="execute"
        )
        entries = await self.repository.lock_by_ids(order_id, entry_ids)
        if len(entries) != len(entry_ids):
            raise ErrTestOrderEntryNotFound()
        for entry in entries:
            if entry.assignee_user_id and entry.assignee_user_id != user_id and role != "owner":
                raise ErrTestOrderEntryAssigneeLocked()
        marked = 0
        for entry in entries:
            if entry.status != TestOrderEntryStatus.PENDING.value:
                continue
            entry.status = TestOrderEntryStatus.PASSED.value
            entry.executor_user_id = user_id
            entry.executed_at = datetime.now(UTC)
            marked += 1
        await self.repository.commit()
        return {"markedCount": marked, "skippedCount": len(entries) - marked}

    async def list(
        self, user_id: str, order_id: str, query: EntryQuery | None = None
    ) -> dict[str, Any]:
        await self.ensure_order_access(user_id, order_id, action="read")
        query = query or EntryQuery()
        if (
            query.page < 1
            or not 1 <= query.page_size <= 100
            or (query.status and query.status not in STATUSES)
        ):
            raise ErrBadRequest()
        result = await TestOrderReadRepository(self.repository.session).page(
            order_id, user_id, query
        )
        result["items"] = [dump(TestOrderEntrySummary, row) for row in result["items"]]
        return result

    async def detail(self, user_id: str, order_id: str, entry_id: str) -> dict[str, Any]:
        await self.ensure_order_access(user_id, order_id, action="read")
        row = await TestOrderReadRepository(self.repository.session).detail(order_id, entry_id)
        if row is None:
            raise ErrTestOrderEntryNotFound()
        return dump(TestOrderEntryResponse, row)

    async def lookup(
        self, user_id: str, order_id: str, case_ids: builtins.list[str]
    ) -> dict[str, Any]:
        await self.ensure_order_access(user_id, order_id, action="read")
        if not case_ids or len(case_ids) > 500 or any(not value.strip() for value in case_ids):
            raise ErrBadRequest()
        rows = await TestOrderReadRepository(self.repository.session).lookup(order_id, case_ids)
        return list_payload([dump(TestOrderEntrySummary, row) for row in rows])

    async def assign(
        self,
        user_id: str,
        order_id: str,
        entry_ids: builtins.list[str],
        assignee_user_id: str,
    ) -> dict[str, Any]:
        """分配执行人：仅项目所有者，空串表示取消分配。"""
        project, _role = await self.orders.lock_execution_access(user_id, order_id, action="manage")
        assignee = assignee_user_id.strip()
        if assignee and not await self.orders.is_assignable_member(project, assignee):
            raise ErrTestOrderAssigneeInvalid()
        entries = await self.repository.lock_by_ids(order_id, entry_ids)
        if len(entries) != len(entry_ids):
            raise ErrTestOrderEntryNotFound()
        for entry in entries:
            entry.assignee_user_id = assignee
        await self.repository.commit()
        return list_payload([dump(TestOrderEntryResponse, entry) for entry in entries])

    async def delete(self, user_id: str, order_id: str, entry_id: str) -> dict:
        entry = await self.repository.get_entry(entry_id)
        if entry is None or entry.order_id != order_id:
            raise ErrTestOrderEntryNotFound()
        await self.ensure_order_access(user_id, order_id, action="write")
        await self.deletion.delete(self.repository.session, entry)
        await self.repository.commit()
        return {}
