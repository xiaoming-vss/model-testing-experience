"""Stage editors validate using the same artifact contracts as generation."""

import json
from pathlib import Path

import pytest
from support.ai_execution import AsyncSessionAdapter  # noqa: F401
from support.ai_execution import db as db
from support.requirement_analysis import example

from testing_agent.core.errors import AppError
from testing_agent.repositories.ai_generate_task import AiGenerateTaskRepository
from testing_agent.services.generation_artifact_validation import validate_generation_artifact


async def test_requirement_artifact_requires_its_contract(db):  # noqa: F811
    repository = AiGenerateTaskRepository(AsyncSessionAdapter(db))
    content, format_ = await validate_generation_artifact(
        repository,
        "requirement_analysis",
        "extracting_text",
        json.dumps(example("readable-material")),
        {},
    )
    assert format_ == "json"
    assert json.loads(content)["schemaVersion"]
    with pytest.raises(AppError):
        await validate_generation_artifact(
            repository, "requirement_analysis", "extracting_text", "{}", {}
        )


async def test_requirement_review_artifact_is_validated_without_a_gate(db):  # noqa: F811
    repository = AiGenerateTaskRepository(AsyncSessionAdapter(db))
    review = json.loads(
        (Path(__file__).parent / "fixtures/requirement_review/blocked.example.json").read_text()
    )
    content, format_ = await validate_generation_artifact(
        repository,
        "requirement_analysis",
        "requirement_review",
        json.dumps(review),
        {},
    )
    assert format_ == "json"
    assert json.loads(content)["reviewStatus"] == "blocked"
    review["reviewStatus"] = "passed"
    with pytest.raises(AppError):
        await validate_generation_artifact(
            repository,
            "requirement_analysis",
            "requirement_review",
            json.dumps(review),
            {},
        )


async def test_function_stage_rejects_invalid_json(db):  # noqa: F811
    repository = AiGenerateTaskRepository(AsyncSessionAdapter(db))
    with pytest.raises(AppError):
        await validate_generation_artifact(repository, "function", "case_names", "{bad", {})
    with pytest.raises(AppError):
        await validate_generation_artifact(repository, "function", "case_names", "[]", {})


async def test_test_scope_edit_validates_references_and_rejects_legacy(db):  # noqa: F811
    repository = AiGenerateTaskRepository(AsyncSessionAdapter(db))
    value = {
        "schemaVersion": "1.0",
        "artifactType": "test_scope_impact_risk",
        "testObjects": [
            {
                "id": "TO1",
                "name": "记录",
                "type": "数据",
                "description": "关注记录",
                "sourceBlockIds": ["b1"],
                "basisStatus": "confirmed",
            }
        ],
        "impactAreas": [],
        "risks": [],
        "openQuestions": [],
    }
    source = {"sourceContent": json.dumps({"materialBlocks": [{"id": "b1"}], "questions": []})}
    content, _ = await validate_generation_artifact(
        repository, "function", "requirement_analysis", json.dumps(value), source
    )
    assert json.loads(content) == value
    value["testObjects"][0]["sourceBlockIds"] = ["missing"]
    with pytest.raises(AppError):
        await validate_generation_artifact(
            repository, "function", "requirement_analysis", json.dumps(value), source
        )
    legacy = {"functionalOverview": {"purpose": "历史"}}
    with pytest.raises(AppError):
        await validate_generation_artifact(
            repository, "function", "requirement_analysis", json.dumps(legacy), {}
        )


def test_downstream_rejects_old_analysis_and_accepts_current_contract():
    from testing_agent.domain.test_scope_analysis import parse_test_scope

    current = {
        "schemaVersion": "1.0",
        "artifactType": "test_scope_impact_risk",
        "testObjects": [],
        "impactAreas": [],
        "risks": [],
        "openQuestions": [],
    }
    assert parse_test_scope(json.dumps(current)) == current
    with pytest.raises(ValueError, match="重新生成并审核"):
        parse_test_scope(json.dumps({"functionalOverview": {}}))


async def test_function_review_metadata_stays_in_candidate_only(db):  # noqa: F811
    from testing_agent.services.ai_task_output import (
        generated_function_cases,
        validate_function_candidate_cases,
    )

    repository = AiGenerateTaskRepository(AsyncSessionAdapter(db))
    case = {"case_id": "C1", "case_title": "保存", "case_module": "编辑"}
    baseline = validate_function_candidate_cases([case])
    data = {
        "cases": [{**case, "sourcePoints": [{"stage": "case_names", "pointId": "P1"}]}],
        "reviewIssues": [{"kind": "unmet_target", "caseIds": ["C1"], "testPointIds": ["P1"]}],
    }
    content, format_ = await validate_generation_artifact(
        repository, "function", "detailed_cases", json.dumps(data), {}
    )
    assert format_ == "yaml"
    assert json.loads(content) == data
    assert validate_function_candidate_cases(generated_function_cases(content)) == baseline


async def test_condition_links_are_bound_to_frozen_points_and_paired_steps(db):  # noqa: F811
    repository = AiGenerateTaskRepository(AsyncSessionAdapter(db))
    goal = {
        "id": "G1",
        "context": "会员",
        "action": "续费",
        "expected": "有效期增加",
        "pointIds": ["P1"],
        "materialBlockIds": ["A"],
    }
    snapshot = {"source": {}, "config": {"caseNames": json.dumps({"acceptanceCriteria": [goal]})}}
    case = {
        "case_id": "C1",
        "case_module": "会员",
        "case_title": "续费",
        "sourcePoints": [{"stage": "case_names", "pointId": "P1"}],
        "test_steps": ["1. 续费"],
        "expected_results": ["1. 有效期增加"],
    }
    link = {
        "assertionId": "G1.1",
        "assertion": "有效期增加",
        "caseId": "C1",
        "step": 1,
        "action": "1. 续费",
        "expected": "1. 有效期增加",
    }
    evidence = {**goal, "status": "mapped", "evidence": [link]}

    async def verify(rows, editing=False):
        return await validate_generation_artifact(
            repository,
            "function",
            "detailed_cases",
            json.dumps({"cases": [case], "acceptanceEvidence": rows}),
            snapshot,
            editing=editing,
        )

    await verify([evidence])
    for rows in (
        [],
        [dict(evidence, expected="通过")],
        [dict(evidence, evidence=[])],
        [dict(evidence, evidence=[link, link])],
    ):
        with pytest.raises(AppError):
            await verify(rows)
    for change in (
        {"step": 0},
        {"step": True},
        {"step": 2},
        {"caseId": "C2"},
        {"action": "旧步骤"},
        {"expected": "旧结果"},
    ):
        with pytest.raises(AppError):
            await verify([dict(evidence, evidence=[{**link, **change}])])
    case["expected_results"][0] = "1. 有效期延长一个月"
    updated, _ = await verify([evidence], editing=True)
    row = json.loads(updated)["acceptanceEvidence"][0]
    assert row["status"] == "needs_review"
    assert row["evidence"][0]["expected"] == case["expected_results"][0]
