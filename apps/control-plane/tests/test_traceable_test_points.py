"""Validation of traceable test points and their frozen sources."""

import json

import pytest

from testing_agent.domain.traceable_test_points import validate_traceable_test_points


def refs() -> dict:
    return {
        "materialBlockIds": ["B1"],
        "testObjectIds": ["T1"],
        "impactAreaIds": [],
        "riskIds": [],
        "materialQuestionIds": [],
        "scopeQuestionIds": [],
    }


def artifact() -> dict:
    return {
        "schemaVersion": "1.0",
        "artifactType": "traceable_test_points",
        "reviewStatus": "independent_reviewed",
        "testPoints": [
            {
                "id": "P1",
                "module": "配置",
                "dimension": "功能场景",
                "name": "【配置】验证保存配置",
                "basis": "direct",
                **refs(),
            }
        ],
        "coverageGaps": [],
    }


def sources() -> tuple[dict, dict]:
    return (
        {"materialBlocks": [{"id": "B1"}], "questions": []},
        {"testObjects": [{"id": "T1"}], "impactAreas": [], "risks": [], "openQuestions": []},
    )


def test_accepts_traceable_point_against_frozen_sources() -> None:
    validate_traceable_test_points(artifact(), *sources())


def test_rejects_unknown_material_reference() -> None:
    value = artifact()
    value["testPoints"][0]["materialBlockIds"] = ["other"]
    with pytest.raises(ValueError, match="materialBlockIds"):
        validate_traceable_test_points(value, *sources())


def test_rejects_invalid_name_and_duplicate_id() -> None:
    value = artifact()
    value["testPoints"][0]["name"] = "【错误】验证保存配置"
    with pytest.raises(ValueError, match="功能项"):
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
    assert json.loads(content)["testPoints"][0]["id"] == "P1"
    scope["testObjects"] = []
    with pytest.raises(AppError):
        await _artifact("function", "case_names", source, config, config, None)


def test_condition_ledger_rejects_stale_sources_and_ambiguous_coverage() -> None:
    value = artifact()
    criterion = {
        "id": "G1",
        "context": "新配置",
        "action": "提交",
        "expected": "保存成功",
        "materialBlockIds": ["B1"],
        "pointIds": ["P1"],
    }
    value["acceptanceCriteria"] = [criterion]
    validate_traceable_test_points(value, *sources())
    for change in (
        {"pointIds": ["old"]},
        {"materialBlockIds": ["missing"]},
        {"exclusionReason": "无依据"},
        {"pointIds": []},
    ):
        with pytest.raises(ValueError):
            validate_traceable_test_points(
                {**value, "acceptanceCriteria": [{**criterion, **change}]}, *sources()
            )
    with pytest.raises(ValueError):
        validate_traceable_test_points(
            {**value, "acceptanceCriteria": [criterion, criterion]}, *sources()
        )


def reviewed_points():
    value = artifact()
    p = value["testPoints"][0]
    value["testPoints"].append(dict(p, id="P2", name="【配置】验证更新"))
    p["confirmedCriteria"] = {"expectedResult": "已保存"}
    value["acceptanceCriteria"] = [
        dict(
            id="G1",
            context="配置",
            action="提交",
            expected="成功",
            materialBlockIds=["B1"],
            pointIds=["P1"],
        )
    ]
    value["reviewStatus"] = "independent_review_failed"
    value["coverageGaps"] = [
        dict(id="gap", description="缺口", blockedCoverage="缺少说明", **refs())
    ]
    value["reviewIssues"] = [
        dict(
            kind="missing" if target is None else "unsupported",
            targetType=kind,
            targetId=target,
            issue="复核来源",
            suggestion="确认",
            **refs(),
        )
        for kind, target in [
            ("testPoint", "P1"),
            ("testPoint", "P2"),
            ("missing", None),
            ("coverageGap", "gap"),
        ]
    ]
    validate_traceable_test_points(value, *sources())
    return value


def test_edit_cannot_drop_conditions_or_clear_all_points():
    from testing_agent.domain.point_edits import reconcile_point_edit

    old = reviewed_points()
    with pytest.raises(ValueError, match="G1"):
        reconcile_point_edit(old, artifact())
    with pytest.raises(ValueError, match="清空"):
        reconcile_point_edit(artifact(), dict(artifact(), testPoints=[]))
    with pytest.raises(ValueError, match="清空"):
        reconcile_point_edit(old, dict(old, testPoints=[]))


@pytest.mark.parametrize("shared", [True, False])
def test_point_deletion_preserves_remaining_review_and_marks_transfer(shared):
    from copy import deepcopy

    from testing_agent.domain.point_edits import reconcile_point_edit

    old = reviewed_points()
    if shared:
        old["acceptanceCriteria"][0]["pointIds"].append("P2")
    edited = deepcopy(old)
    edited["testPoints"].pop(0)
    edited.pop("reviewIssues")
    goal = edited["acceptanceCriteria"][0]
    goal.update(pointIds=["P2"])
    reconcile_point_edit(old, edited)
    validate_traceable_test_points(edited, *sources())
    assert goal["needsReview"] and "变更" in goal["reviewReason"]
    assert edited["reviewIssues"] == old["reviewIssues"][1:]
    assert edited["reviewStatus"] == "self_review_only"


def test_deleting_only_point_requires_explicit_exclusion():
    from copy import deepcopy

    from testing_agent.domain.point_edits import reconcile_point_edit

    old = reviewed_points()
    old["testPoints"].pop()
    old["reviewIssues"].pop(1)
    edited = deepcopy(old)
    edited["testPoints"] = []
    edited["acceptanceCriteria"][0].update(pointIds=[], exclusionReason="人工删除 P1")
    reconcile_point_edit(old, edited)
    validate_traceable_test_points(edited, *sources())


def test_renamed_point_loses_stale_confirmation_without_losing_other_reviews():
    from copy import deepcopy

    from testing_agent.domain.point_edits import reconcile_point_edit

    old = reviewed_points()
    edited = deepcopy(old)
    edited["testPoints"][0]["name"] = "【配置】验证恢复默认值"
    edited["reviewIssues"] = []
    reconcile_point_edit(old, edited)
    validate_traceable_test_points(edited, *sources())
    assert "confirmedCriteria" not in edited["testPoints"][0]
    assert edited["reviewIssues"] == old["reviewIssues"]
    goal = edited["acceptanceCriteria"][0]
    assert goal["needsReview"] and "P1" in goal["reviewReason"] and "失效" in goal["reviewReason"]
    goal["needsReview"] = False
    with pytest.raises(ValueError, match="复核"):
        validate_traceable_test_points(edited, *sources())


def test_unconfirmed_only_points_and_goals_require_explicit_expectation():
    material, scope = sources()
    material["functions"] = [
        dict(sections=[dict(items=[dict(status="unconfirmed", materialBlockIds=["B1"])])])
    ]
    value = artifact()
    with pytest.raises(ValueError, match="待确认"):
        validate_traceable_test_points(value, material, scope)
    material["materialBlocks"].append({"id": "B2"})
    value["testPoints"][0]["materialBlockIds"].append("B2")
    value["acceptanceCriteria"] = reviewed_points()["acceptanceCriteria"]
    with pytest.raises(ValueError, match="G1"):
        validate_traceable_test_points(value, material, scope)
    value["testPoints"][0]["confirmedCriteria"] = {"expectedResult": "成功"}
    validate_traceable_test_points(value, material, scope)
