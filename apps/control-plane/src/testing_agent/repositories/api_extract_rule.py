from __future__ import annotations

from sqlalchemy import select

from testing_agent.models.api_extract_rule import ApiExtractRule
from testing_agent.repositories.base import ResourceRepository


class ApiExtractRuleRepository(ResourceRepository):
    model = ApiExtractRule
    id_column = "extract_rule_id"

    async def get_rule(self, extract_rule_id: str) -> ApiExtractRule | None:
        return await self.session.scalar(
            select(ApiExtractRule).where(
                ApiExtractRule.extract_rule_id == extract_rule_id,
            )
        )

    async def list_by_cases(
        self, case_ids: list[str], *, for_share: bool = False
    ) -> list[ApiExtractRule]:
        if not case_ids:
            return []
        query = (
            select(ApiExtractRule)
            .where(ApiExtractRule.case_id.in_(case_ids))
            .order_by(ApiExtractRule.order_no, ApiExtractRule.id)
        )
        if for_share:
            query = query.with_for_update(read=True).execution_options(populate_existing=True)
        return list((await self.session.scalars(query)).all())

    async def list_by_case(self, case_id: str) -> list[ApiExtractRule]:
        return await self.list_by_cases([case_id])

    def add(self, rule: ApiExtractRule) -> None:
        self.session.add(rule)

    async def refresh(self, rule: ApiExtractRule) -> None:
        await self.session.refresh(rule)
