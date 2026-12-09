from __future__ import annotations

from sqlalchemy import select

from testing_agent.models.api_assert_rule import ApiAssertRule
from testing_agent.repositories.base import ResourceRepository


class ApiAssertRuleRepository(ResourceRepository):
    model = ApiAssertRule
    id_column = "assert_rule_id"

    async def get_rule(self, assert_rule_id: str) -> ApiAssertRule | None:
        return await self.session.scalar(
            select(ApiAssertRule).where(
                ApiAssertRule.assert_rule_id == assert_rule_id,
            )
        )

    async def list_by_cases(
        self, case_ids: list[str], *, for_share: bool = False
    ) -> list[ApiAssertRule]:
        if not case_ids:
            return []
        query = (
            select(ApiAssertRule)
            .where(ApiAssertRule.case_id.in_(case_ids))
            .order_by(ApiAssertRule.order_no, ApiAssertRule.id)
        )
        if for_share:
            query = query.with_for_update(read=True).execution_options(populate_existing=True)
        return list((await self.session.scalars(query)).all())

    async def list_by_case(self, case_id: str) -> list[ApiAssertRule]:
        return await self.list_by_cases([case_id])

    def add(self, rule: ApiAssertRule) -> None:
        self.session.add(rule)

    async def refresh(self, rule: ApiAssertRule) -> None:
        await self.session.refresh(rule)
