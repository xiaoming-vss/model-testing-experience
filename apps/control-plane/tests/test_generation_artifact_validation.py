"""Stage editors validate using the same artifact contracts as generation."""

import json
from pathlib import Path

import pytest
from support.requirement_analysis import example
from support.requirement_versions import (
    detailed_cases,
    frozen_point,
    points_artifact,
    scope_artifact,
)

from testing_agent.core.errors import AppError
from testing_agent.services.generation_artifact_validation import (
    strict_json_object,
    validate_generation_artifact,
)


async def test_requirement_artifact_requires_its_contract():
    content, format_ = await validate_generation_artifact(
        "requirement_analysis",
        "extracting_text",
        json.dumps(example("readable-material")),
        {},
    )
    assert format_ == "json"
    assert json.loads(content)["schemaVersion"]
    with pytest.raises(AppError):
        await validate_generation_artifact("requirement_analysis", "extracting_text", "{}", {})


async def test_requirement_review_artifact_is_validated_without_a_gate():
    review = json.loads(
        (Path(__file__).parent / "fixtures/requirement_review/blocked.example.json").read_text()
    )
    content, format_ = await validate_generation_artifact(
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
            "requirement_analysis",
            "requirement_review",
            json.dumps(review),
            {},
        )


async def test_function_stage_rejects_invalid_json():
    with pytest.raises(AppError):
        await validate_generation_artifact("function", "case_names", "{bad", {})
    with pytest.raises(AppError):
        await validate_generation_artifact("function", "case_names", "[]", {})


async def test_test_scope_edit_validates_references_and_rejects_legacy():
    value = {
        "schemaVersion": "2.0",
        "artifactType": "test_scope_impact_risk",
        "nonTestableBlocks": [],
        "testObjects": [
            {
                "id": "TO1",
                "name": "记录",
                "type": "数据",
                "description": "关注记录",
                "sourceBlockIds": ["b1"],
                "basisStatus": "confirmed",
                "entries": ["保存"],
                "exclusions": [],
            }
        ],
        "impactAreas": [],
        "risks": [],
        "openQuestions": [],
    }
    source = {"sourceContent": json.dumps({"materialBlocks": [{"id": "b1"}], "questions": []})}
    content, _ = await validate_generation_artifact(
        "function", "requirement_analysis", json.dumps(value), source
    )
    assert json.loads(content) == value
    value["testObjects"][0]["sourceBlockIds"] = ["missing"]
    with pytest.raises(AppError):
        await validate_generation_artifact(
            "function", "requirement_analysis", json.dumps(value), source
        )
    legacy = {"functionalOverview": {"purpose": "历史"}}
    with pytest.raises(AppError):
        await validate_generation_artifact(
            "function", "requirement_analysis", json.dumps(legacy), {}
        )


def test_downstream_rejects_old_analysis_and_accepts_current_contract():
    from testing_agent.domain.test_scope_analysis import parse_test_scope

    current = {
        "schemaVersion": "2.0",
        "artifactType": "test_scope_impact_risk",
        "nonTestableBlocks": [],
        "testObjects": [],
        "impactAreas": [],
        "risks": [],
        "openQuestions": [],
    }
    assert parse_test_scope(json.dumps(current)) == current
    with pytest.raises(ValueError, match="重新生成并审核"):
        parse_test_scope(json.dumps({"functionalOverview": {}}))


async def test_detailed_case_review_metadata_stays_in_candidate_only():
    from testing_agent.services.ai_task_output import (
        generated_function_cases,
        validate_function_candidate_cases,
    )

    case = {"case_id": "C1", "case_title": "保存", "case_module": "编辑"}
    baseline = validate_function_candidate_cases([case])
    data = {
        "cases": [{**case, "sourcePoints": [{"stage": "case_names", "pointId": "tp-1"}]}],
        "reviewIssues": [{"kind": "unmet_target", "caseIds": ["C1"], "testPointIds": ["tp-1"]}],
    }
    content, format_ = await validate_generation_artifact(
        "function", "detailed_cases", json.dumps(data), {}
    )
    assert format_ == "yaml"
    assert json.loads(content) == data
    assert validate_function_candidate_cases(generated_function_cases(content)) == baseline


async def test_condition_links_are_bound_to_frozen_points_and_paired_steps():
    goal = dict(assertionId="tp-1.a1", pointId="tp-1", check="有效期增加", materialBlockIds=["A"])
    snapshot = {
        "source": {},
        "config": {"caseNames": json.dumps({"testPoints": [frozen_point(goal)]})},
    }
    case = {
        "case_id": "C1",
        "case_module": "会员",
        "case_title": "续费",
        "sourcePoints": [{"stage": "case_names", "pointId": "tp-1"}],
        "test_steps": ["1. 续费"],
        "expected_results": ["1. 有效期增加"],
    }
    link = {
        "caseId": "C1",
        "step": 1,
        "action": "1. 续费",
        "expected": "1. 有效期增加",
    }
    evidence = {**goal, "status": "mapped", "evidence": [link]}

    async def verify(rows, editing=False):
        return await validate_generation_artifact(
            "function",
            "detailed_cases",
            json.dumps({"cases": [case], "assertionEvidence": rows}),
            snapshot,
            editing=editing,
        )

    await verify([evidence])
    for rows in (
        [],
        [dict(evidence, check="通过")],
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
    row = json.loads(updated)["assertionEvidence"][0]
    assert row["status"] == "needs_review"
    assert row["evidence"][0]["expected"] == case["expected_results"][0]


async def test_current_library_and_repairs_require_real_source_links():
    from testing_agent.models.function_test_case import FunctionTestCase
    from testing_agent.services.historical_test_case_inputs import freeze_historical_case

    row = FunctionTestCase(
        case_id="c",
        suite_id="s",
        module="导出",
        title="下载",
        content_json={"preconditions": [], "steps": [{"action": "提交", "expected": "成功"}]},
    )
    original = freeze_historical_case(row, "req")
    source = {
        "source": {"sourceContent": json.dumps({"materialBlocks": [{"id": "b"}]})},
        "config": {
            "caseNames": points_artifact(),
            "historyCasePlanning": {"currentCases": [original]},
        },
    }
    ref = {"stage": "material", "pointId": "b", "assertion": "提交成功"}
    finding = {
        "origin": "current",
        "decision": "reuse",
        "caseId": "c",
        "caseSnapshotId": original["caseSnapshotId"],
        "original": original,
        "coveredAssertionIds": ["tp-1.a1"],
        "pointRefs": [ref, {"stage": "case_names", "pointId": "tp-1"}],
    }
    artifact = {
        "historicalCaseFindings": [finding],
        "assertionEvidence": [
            dict(
                assertionId="tp-1.a1",
                pointId="tp-1",
                check="展示结果",
                materialBlockIds=["B1"],
                historicalCaseId="c",
                status="historical",
                evidence=[],
            )
        ],
        "cases": [],
        "coverageChecks": [
            {"caseId": "c", "blockId": "b", "target": "提交成功", "status": "matched"}
        ],
    }

    async def validate():
        await validate_generation_artifact(
            "function", "detailed_cases", json.dumps(artifact), source
        )

    await validate()
    ref["assertion"] = "跳过验证"
    with pytest.raises(AppError):
        await validate()
    ref["assertion"] = "提交成功"
    artifact["sharedChecks"] = [{"caseIds": ["c", "foreign"]}]
    with pytest.raises(AppError):
        await validate()
    del artifact["sharedChecks"]
    finding["pointRefs"][1]["pointId"] = "foreign"
    with pytest.raises(AppError):
        await validate()


async def test_joint_members_must_use_distinct_retained_cases_and_real_steps():
    from testing_agent.domain.functional_coverage import validate_joint_checks

    refs = [dict(stage="case_names", pointId="p")]
    retained = [
        dict(caseId=k, decision="reuse", original=dict(steps=[{}]), pointRefs=refs)
        for k in ("a", "b")
    ]
    members = [dict(caseId=k, branch=k, steps=[1]) for k in ("a", "b")]
    artifact = dict(
        historicalCaseFindings=retained,
        jointChecks=[dict(members=members, sources=refs, target="不可重试", execution="回查")],
    )
    validate_joint_checks(artifact)
    for change in (
        dict(caseId="a"),
        dict(caseId="missing"),
        dict(steps=[2]),
        dict(steps=[True]),
        dict(steps=[1, 1]),
    ):
        members[1] = dict(caseId="b", branch="执行中", steps=[1]) | change
        with pytest.raises(ValueError):
            validate_joint_checks(artifact)
    members[1] = dict(caseId="b", branch="执行中", steps=[1])
    retained[1]["decision"] = "invalidate"
    with pytest.raises(ValueError):
        validate_joint_checks(artifact)


async def test_pending_cannot_hide_confirmed_requirements_or_claim_evidence():
    from testing_agent.domain.acceptance_evidence import validate_evidence
    from testing_agent.domain.functional_coverage import validate_pending

    item = dict(text="文案", status="unconfirmed", materialBlockIds=["b"])
    material = dict(functions=[dict(sections=[dict(items=[item])])])
    goal = dict(assertionId="tp-1.a1", check="文案", materialBlockIds=["b"], pointId="tp-1")
    artifact = dict(
        cases=[],
        assertionEvidence=[dict(goal, status="pending", evidence=[])],
        pendingConfirmations=[dict(blockId="b", items=["文案"])],
    )
    validate_pending(artifact, material, {})
    validate_evidence(artifact, [frozen_point(goal)])
    with pytest.raises(ValueError):
        validate_pending(
            artifact,
            material,
            dict(testPoints=[dict(id="tp-1", confirmedCriteria=dict(expectedResult="已确认"))]),
        )
    item["status"] = "confirmed"
    with pytest.raises(ValueError):
        validate_pending(artifact, material, {})
    artifact["assertionEvidence"][0]["evidence"] = [{}]
    with pytest.raises(ValueError):
        validate_evidence(artifact, [frozen_point(goal)])


@pytest.mark.parametrize("history", [None, {}, {"currentCases": []}])
async def test_external_case_checks_frozen_links_once(history, monkeypatch):
    from unittest.mock import Mock

    from testing_agent.services import agent_external_rules as external
    from testing_agent.services import generation_artifact_validation as shared

    check = Mock(wraps=shared.validate_coverage_links)
    monkeypatch.setattr(shared, "validate_coverage_links", check)
    monkeypatch.setattr(external, "validate_coverage_links", check)
    config = {"caseNames": points_artifact()}
    if history is not None:
        config["historyCasePlanning"] = history
    snapshot = {"config": config, "source": {"sourceContent": "{}"}}
    artifact = dict(json.loads(detailed_cases()), historicalCaseFindings=[])
    case = artifact["cases"][0]
    await external.validate_external("detailed_cases", json.dumps(artifact), snapshot, {})
    check.assert_called_once()
    case["sourcePoints"].append({"stage": "case_names", "pointId": "unknown"})
    with pytest.raises(external.ExternalInputError):
        await external.validate_external("detailed_cases", json.dumps(artifact), snapshot, {})


async def test_external_pending_only_point_does_not_require_fabricated_coverage():
    from testing_agent.services.agent_external_rules import ExternalInputError, validate_external

    item = dict(text="文案", status="unconfirmed", materialBlockIds=["b"])
    material = dict(functions=[dict(sections=[dict(items=[item])])])
    goal = dict(assertionId="tp-2.a1", check="文案", materialBlockIds=["b"], pointId="tp-2")
    point = dict(frozen_point(goal), materialBlockIds=["b"])
    points = points_artifact()
    points["testPoints"].append(point)
    snapshot = dict(config=dict(caseNames=points), source=dict(sourceContent=json.dumps(material)))
    artifact = json.loads(detailed_cases())
    artifact["assertionEvidence"].append(dict(goal, status="pending", evidence=[]))
    artifact["pendingConfirmations"] = [dict(blockId="b", items=["文案"])]
    await validate_external("detailed_cases", json.dumps(artifact), snapshot, {})
    point["materialBlockIds"].append("confirmed")
    with pytest.raises(ExternalInputError):
        await validate_external("detailed_cases", json.dumps(artifact), snapshot, {})
    point["materialBlockIds"].pop()
    item["status"] = "confirmed"
    snapshot["source"]["sourceContent"] = json.dumps(material)
    with pytest.raises(ExternalInputError):
        await validate_external("detailed_cases", json.dumps(artifact), snapshot, {})


def test_material_blocks_form_a_complete_disjoint_partition():
    from testing_agent.domain.test_scope_analysis import validate_test_scope

    material = dict(materialBlocks=[dict(id="B1"), dict(id="B2")])
    scope = scope_artifact()
    with pytest.raises(ValueError, match="遗漏"):
        validate_test_scope(scope, material)
    ignored = dict(blockId="B2", reason="目录")
    scope["nonTestableBlocks"] = [ignored]
    validate_test_scope(scope, material)
    for key in ("B1", "B2", "unknown"):
        with pytest.raises(ValueError):
            validate_test_scope(
                dict(scope, nonTestableBlocks=[ignored, dict(blockId=key, reason="标题")]), material
            )


@pytest.mark.parametrize(
    "value",
    ["1e999", "-1e999", "NaN", "Infinity"],
)
def test_invalid_nested_json_is_a_business_error(value):
    with pytest.raises(AppError) as error:
        strict_json_object('{"nested":[' + value + "]}")
    assert error.value.http_code == 400


def test_excessive_json_nesting_is_a_business_error(monkeypatch):
    def too_deep(*args, **kwargs):
        raise RecursionError

    monkeypatch.setattr(json, "loads", too_deep)
    with pytest.raises(AppError) as error:
        strict_json_object('{"nested":[]}')
    assert error.value.http_code == 400
