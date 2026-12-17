"""Read-only planning keeps successful adoption separate from the last attempt."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from testing_agent.services.agent_goal_plan import goal_plan


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"last_status": "error"}, "failed"),
        ({"last_status": "canceled"}, "failed"),
        ({"current_candidate_id": "C", "last_status": "failed"}, "reuse"),
        ({"candidate_count": 2, "last_status": "failed"}, "inspect"),
        ({"current_candidate_id": "C", "invalidated_at": datetime.now(UTC)}, "invalid"),
        ({"current_candidate_id": "C", "active_attempt_id": "A"}, "wait"),
    ],
)
async def test_existing_result_stops_dependency_expansion(changes, expected):
    values = dict(
        stage="case_names",
        active_attempt_id=None,
        current_candidate_id=None,
        candidate_count=0,
        last_status=None,
        invalidated_at=None,
    )
    chain = SimpleNamespace(
        candidate_statuses=AsyncMock(return_value=[SimpleNamespace(**(values | changes))])
    )
    result = await goal_plan(chain, "R", "U", "case_names", False, has_document=True)
    assert [step.action for step in result.steps] == [expected]
    assert result.next_stage == (None if expected == "reuse" else "case_names")
    chain.candidate_statuses.assert_awaited_once_with("R", "function", "U")


async def test_missing_configuration_does_not_schedule_upstream():
    chain = SimpleNamespace(candidate_statuses=AsyncMock(return_value=[]))
    result = await goal_plan(chain, "R", "U", "detailed_cases", True, has_document=True)
    assert [step.action for step in result.steps] == ["configure"]
    chain.candidate_statuses.assert_awaited_once_with("R", "function", "U")
