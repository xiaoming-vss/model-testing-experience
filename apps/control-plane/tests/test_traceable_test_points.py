"""Validation of traceable test points and their frozen sources."""

import json
from copy import deepcopy

import pytest
from support.requirement_versions import points_artifact

from testing_agent.domain.point_edits import reconcile_point_edit
from testing_agent.domain.traceable_test_points import validate_traceable_test_points


def refs() -> dict:
    return {
        "materialBlockIds": ["B1"],
        "testObjectIds": ["TO1"],
        "impactAreaIds": [],
        "riskIds": [],
        "materialQuestionIds": [],
        "scopeQuestionIds": [],
    }


def artifact() -> dict:
    return dict(points_artifact(), reviewStatus="independent_reviewed")


def sources() -> tuple[dict, dict]:
    return (
        {"materialBlocks": [{"id": "B1"}], "questions": []},
        {"testObjects": [{"id": "TO1"}], "impactAreas": [], "risks": [], "openQuestions": []},
    )


def test_accepts_traceable_point_against_frozen_sources() -> None:
    validate_traceable_test_points(artifact(), *sources())


def test_rejects_unknown_material_reference() -> None:
    value = artifact()
    value["testPoints"][0]["materialBlockIds"] = ["other"]
    with pytest.raises(ValueError, match="materialBlockIds"):
        validate_traceable_test_points(value, *sources())


def test_rejects_invalid_title_and_duplicate_id() -> None:
    value = artifact()
    value["testPoints"][0]["title"] = " "
    with pytest.raises(ValueError, match="title"):
        validate_traceable_test_points(value, *sources())
    value = artifact()
    value["testPoints"].append(dict(value["testPoints"][0]))
    with pytest.raises(ValueError, match="标识重复"):
        validate_traceable_test_points(value, *sources())


async def test_stage_validates_frozen_material_and_analysis() -> None:
    from testing_agent.core.errors import AppError
    from testing_agent.services.generation_artifact_validation import validate_generation_artifact

    material, scope = sources()
    snapshot = {
        "source": {"sourceContent": json.dumps(material)},
        "config": {"requirementAnalysis": scope},
    }
    points = artifact()
    points["testPoints"][0]["confirmedCriteria"] = {"condition": "名称含一个空格"}
    result, _ = await validate_generation_artifact(
        "function", "case_names", json.dumps(points), snapshot
    )
    assert json.loads(result) == points
    scope["testObjects"] = []
    with pytest.raises(AppError):
        await validate_generation_artifact(
            "function", "case_names", json.dumps(artifact()), snapshot
        )


async def test_worker_event_uses_frozen_analysis_for_reference_validation() -> None:
    from testing_agent.core.errors import AppError
    from testing_agent.services.stage_storage.worker_events import _artifact

    material, scope = sources()
    source = {"sourceContent": json.dumps(material)}
    config = {"caseNames": artifact(), "requirementAnalysis": scope}
    content, _ = await _artifact("function", "case_names", source, config, config, None)
    assert json.loads(content)["testPoints"][0]["id"] == "tp-1"
    scope["testObjects"] = []
    with pytest.raises(AppError):
        await _artifact("function", "case_names", source, config, config, None)


@pytest.mark.parametrize(
    "patch",
    [
        dict(id="tp-2.a1"),
        dict(check=" "),
        dict(materialBlockIds=["unknown"]),
        dict(reviewReason="未核对"),
        dict(needsReview=True, exclusionReason="超出范围"),
    ],
)
def test_embedded_assertion_validation(patch):
    value = artifact()
    assertions = value["testPoints"][0]["assertions"]
    assertions[0].update(patch)
    with pytest.raises(ValueError):
        validate_traceable_test_points(value, *sources())


def test_edit_reconciles_only_surviving_review_targets_and_clears_stale_confirmation():
    old = artifact()
    point = old["testPoints"][0]
    point["confirmedCriteria"] = dict(expectedResult="成功")

    def issue(kind, key):
        return dict(
            kind="unsupported",
            targetType=kind,
            targetId=key,
            issue="复核",
            suggestion="补充",
            **refs(),
        )

    old.update(
        reviewStatus="independent_review_failed",
        reviewIssues=[issue("testPoint", "tp-1"), issue("assertion", "tp-1.a1")],
    )
    edited = deepcopy(old)
    edited["testPoints"][0]["assertions"] = [
        dict(id="tp-1.a2", check="取消", materialBlockIds=["B1"], exclusionReason="范围外")
    ]
    reconcile_point_edit(old, edited)
    validate_traceable_test_points(edited, *sources())
    assert "confirmedCriteria" not in edited["testPoints"][0]
    assert edited["reviewStatus"] == "self_review_only"
    assert edited["reviewIssues"] == old["reviewIssues"][:1]
    empty = dict(edited, testPoints=[])
    reconcile_point_edit(edited, empty)
    assert empty["reviewIssues"] == []
    validate_traceable_test_points(empty, *sources())


def test_pending_assertion_requires_confirmation_or_exclusion():
    value = artifact()
    material, scope = sources()
    material["materialBlocks"].append(dict(id="B2"))
    material["functions"] = [
        dict(sections=[dict(items=[dict(status="unconfirmed", materialBlockIds=["B1"])])])
    ]
    point = value["testPoints"][0]
    with pytest.raises(ValueError, match="测试点"):
        validate_traceable_test_points(value, material, scope)
    point["materialBlockIds"].append("B2")
    with pytest.raises(ValueError, match="断言"):
        validate_traceable_test_points(value, material, scope)
    point["confirmedCriteria"] = dict(expectedResult="展示结果")
    validate_traceable_test_points(value, material, scope)


def test_add_point_and_replace_confirmation_resets_review():
    previous = artifact()
    previous["testPoints"][0]["confirmedCriteria"] = dict(expectedResult="旧结果")
    edited = deepcopy(previous)
    point = edited["testPoints"][0]
    point.update(title="再次保存", confirmedCriteria=dict(expectedResult="新结果"))
    edited["testPoints"].append(
        dict(
            point,
            id="tp-2",
            assertions=[dict(id="tp-2.a1", check="再次显示", materialBlockIds=["B1"])],
        )
    )
    reconcile_point_edit(previous, edited)
    validate_traceable_test_points(edited, *sources())
    assert point["confirmedCriteria"] == dict(expectedResult="新结果")
    assert edited["reviewStatus"] == "self_review_only"
    point["assertions"].append(dict(point["assertions"][0]))
    with pytest.raises(ValueError, match="标识重复"):
        validate_traceable_test_points(edited, *sources())
