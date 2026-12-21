"""Exercise stop conditions that must not issue revision packets."""

import json
from types import SimpleNamespace

import pytest

from testing_agent.schemas.agent_review import Record
from testing_agent.services.agent_platform_generation import ExternalInputError
from testing_agent.services.agent_review import record
from testing_agent.services.agent_review_view import view


@pytest.mark.parametrize("route", ["material", "scope", "current"])
def test_upstream_answer_never_promotes_downstream_candidate(route):
    candidate = SimpleNamespace(candidate_id="C", snapshot_id="S", source_snapshot_json={})
    grant = SimpleNamespace(grant_id="G", user_id="U")
    question = dict(id="Q", question="是否允许撤回", critical=False, location="tp-1", route=route)
    report = dict(summary="待核对", suggestion="补充结果", questions=[question])
    check = record(candidate, None, Record(content=json.dumps(report)), grant)
    answer = dict(id="Q", answer="不允许", source="document", evidence="B1")
    body = Record(content=json.dumps(dict(answers=[answer])))
    for _ in range(2):
        check = record(candidate, check, body, grant)
    assert len(check.answers) == 1
    assert view(candidate, check).state == ("ready" if route == "current" else "upstream")
    assert "grantId" not in view(candidate, check).model_dump_json()


def test_decision_stays_with_user_and_unknown_questions_do_not_mutate_report():
    candidate = SimpleNamespace(candidate_id="C", snapshot_id="S", source_snapshot_json={})
    grant = SimpleNamespace(grant_id="G", user_id="U")
    report = dict(summary="无需调整", suggestion=None, questions=[])
    check = record(candidate, None, Record(content=json.dumps(report)), grant)
    answer = dict(id="Q", answer="答复", source="inference", evidence="说明")
    with pytest.raises(ExternalInputError, match="unknown_question"):
        record(candidate, check, Record(content=json.dumps(dict(answers=[answer]))), grant)
    assert view(candidate, check).state == "user_decision"
    assert check.answers == []
