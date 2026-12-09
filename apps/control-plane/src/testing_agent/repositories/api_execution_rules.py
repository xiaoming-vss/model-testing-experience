"""Build the rule fields shared by API case and collection Worker snapshots."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from testing_agent.repositories.api_assert_rule import ApiAssertRuleRepository
from testing_agent.repositories.api_extract_rule import ApiExtractRuleRepository


async def api_execution_rules(
    session: AsyncSession, case_ids: list[str], *, for_share: bool = False
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    rules: dict[str, dict[str, list[dict[str, Any]]]] = {
        case_id: {"extractRules": [], "assertRules": []} for case_id in case_ids
    }
    for rule in await ApiExtractRuleRepository(session).list_by_cases(
        case_ids, for_share=for_share
    ):
        rules[rule.case_id]["extractRules"].append(
            {
                "extractRuleId": rule.extract_rule_id,
                "name": rule.name,
                "enabled": rule.enabled,
                "orderNo": rule.order_no,
                "source": rule.source,
                "sourceExpr": rule.source_expr,
                "varKey": rule.var_key,
                "defaultValue": rule.default_value,
            }
        )
    for assertion in await ApiAssertRuleRepository(session).list_by_cases(
        case_ids, for_share=for_share
    ):
        rules[assertion.case_id]["assertRules"].append(
            {
                "assertRuleId": assertion.assert_rule_id,
                "name": assertion.name,
                "enabled": assertion.enabled,
                "orderNo": assertion.order_no,
                "assertSource": assertion.assert_source,
                "targetExpr": assertion.target_expr,
                "comparator": assertion.comparator,
                "expectedValue": assertion.expected_value,
            }
        )
    return rules
