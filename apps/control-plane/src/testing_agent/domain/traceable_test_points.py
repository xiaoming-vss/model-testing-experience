"""Validate traceable test points against their frozen upstream artifacts."""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator


class TraceableTestPointsError(ValueError):
    """A traceable test-points contract violation with safe path/rule wording."""


@lru_cache(maxsize=1)
def _validator() -> Draft202012Validator:
    path = Path(__file__).parent / "requirement_schemas/traceable-test-points.schema.json"
    return Draft202012Validator(json.loads(path.read_text(encoding="utf-8")))


def pending_blocks(material: dict) -> set[str]:
    confirmed = set()
    pending = set()
    for function in material.get("functions", []):
        for section in function.get("sections", []):
            for item in section.get("items", []):
                if item.get("status") == "confirmed":
                    confirmed.update(item.get("materialBlockIds", []))
                elif item.get("status") == "unconfirmed":
                    pending.update(item.get("materialBlockIds", []))
    return pending - confirmed


def validate_executable_sources(points: list[dict], goals: list[dict], material: dict) -> None:
    """Only an explicit expected result can support an unconfirmed-only source."""
    pending = pending_blocks(material)
    if not pending:
        return
    confirmed = {p["id"] for p in points if p.get("confirmedCriteria", {}).get("expectedResult")}
    for point in points:
        refs = point.get("materialBlockIds")
        if refs and set(refs) <= pending and point["id"] not in confirmed:
            raise TraceableTestPointsError(f"测试点 {point['id']} 仅引用待确认材料，请拆分或暂缓")
    for goal in goals:
        refs = goal.get("materialBlockIds")
        if (
            refs
            and set(refs) <= pending
            and goal.get("pointIds")
            and not set(goal["pointIds"]) <= confirmed
        ):
            raise TraceableTestPointsError(f"验收条件 {goal['id']} 仅引用待确认材料，请拆分或排除")


def validate_traceable_test_points(
    value: dict[str, Any],
    material: dict[str, Any] | None = None,
    analysis: dict[str, Any] | None = None,
) -> None:
    """Check schema, point identity, names and references when upstreams are available."""
    errors = list(_validator().iter_errors(value))
    if errors:
        error = errors[0]
        path = ".".join(str(part) for part in error.absolute_path) or "$"
        raise TraceableTestPointsError(f"测试点格式错误: {path} 不符合 {error.validator} 规则")
    for group in ("testPoints", "coverageGaps"):
        ids = [entry["id"] for entry in value[group]]
        if len(ids) != len(set(ids)):
            raise TraceableTestPointsError(f"{group} 标识重复")
    for index, point in enumerate(value["testPoints"]):
        prefix = f"【{point['module']}】"
        if not any(point["name"].startswith(prefix + verb) for verb in ("验证", "测量", "观察")):
            raise TraceableTestPointsError(f"testPoints[{index}] 名称与功能项不一致")
        if point["name"].startswith((prefix + "测量", prefix + "观察")) and point[
            "dimension"
        ] not in ("性能场景", "长稳场景"):
            raise TraceableTestPointsError(f"testPoints[{index}] 测量场景无效")
    issues = value.get("reviewIssues", [])
    if value["reviewStatus"] == "independent_reviewed" and issues:
        raise TraceableTestPointsError("独立审查通过的产物不能包含未解决问题")
    point_ids = {entry["id"] for entry in value["testPoints"]}
    criterion_ids = set()
    blocks = {row["id"] for row in material["materialBlocks"]} if material is not None else set()
    for row in value.get("acceptanceCriteria", []):
        if row["id"] in criterion_ids or not set(row["pointIds"]) <= point_ids:
            raise TraceableTestPointsError("验收条件编号重复或引用无效测试点")
        criterion_ids.add(row["id"])
        if "reviewReason" in row and not row.get("needsReview"):
            raise TraceableTestPointsError("复核原因必须对应待复核标记")
        if material is not None and not set(row["materialBlockIds"]) <= blocks:
            raise TraceableTestPointsError("验收条件材料引用无效")
        if row["pointIds"] and "exclusionReason" in row:
            raise TraceableTestPointsError("已排除的条件不得声明覆盖")
        if (
            not row["pointIds"]
            and "exclusionReason" not in row
            and value["reviewStatus"] != "independent_review_failed"
        ):
            raise TraceableTestPointsError("未覆盖的验收条件不能通过审查")
    if material is not None:
        validate_executable_sources(
            value["testPoints"], value.get("acceptanceCriteria", []), material
        )
    gap_ids = {entry["id"] for entry in value["coverageGaps"]}
    for issue in issues:
        target_type = issue["targetType"]
        target = issue["targetId"]
        if target_type == "missing":
            if target is not None or issue["kind"] != "missing":
                raise TraceableTestPointsError("审查遗漏问题目标无效")
        elif target not in (point_ids if target_type == "testPoint" else gap_ids):
            raise TraceableTestPointsError("审查问题引用了不存在的目标")
        if not any(
            issue[field]
            for field in (
                "materialBlockIds",
                "materialQuestionIds",
                "testObjectIds",
                "impactAreaIds",
                "riskIds",
                "scopeQuestionIds",
            )
        ):
            raise TraceableTestPointsError("审查问题至少引用一个输入")
    targets = {
        "materialBlockIds": (material, "materialBlocks"),
        "materialQuestionIds": (material, "questions"),
        "testObjectIds": (analysis, "testObjects"),
        "impactAreaIds": (analysis, "impactAreas"),
        "riskIds": (analysis, "risks"),
        "scopeQuestionIds": (analysis, "openQuestions"),
    }
    for group in ("testPoints", "coverageGaps", "reviewIssues"):
        for index, entry in enumerate(value.get(group, [])):
            for field, (source, collection) in targets.items():
                if source is not None:
                    valid = {item["id"] for item in source.get(collection, [])}
                    if not set(entry[field]) <= valid:
                        raise TraceableTestPointsError(
                            f"{group}[{index}].{field} 引用了不存在的标识"
                        )
