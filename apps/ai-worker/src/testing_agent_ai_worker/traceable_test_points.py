"""Validate v2.0 traceable test points with embedded assertions against frozen upstreams."""

import json
import re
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


def validate_executable_sources(points: list[dict], material: dict) -> None:
    """Only an explicit expected result can support an unconfirmed-only source."""
    pending = pending_blocks(material)
    if not pending:
        return
    confirmed = {p["id"] for p in points if p.get("confirmedCriteria", {}).get("expectedResult")}
    for point in points:
        refs = point.get("materialBlockIds")
        if refs and set(refs) <= pending and point["id"] not in confirmed:
            raise TraceableTestPointsError(f"测试点 {point['id']} 仅引用待确认材料，请拆分或暂缓")
        if point["id"] in confirmed:
            continue
        for assertion in point.get("assertions", []):
            if assertion.get("exclusionReason"):
                continue
            assertion_refs = assertion.get("materialBlockIds")
            if assertion_refs and set(assertion_refs) <= pending:
                raise TraceableTestPointsError(
                    f"断言 {assertion['id']} 仅引用待确认材料，请拆分或排除"
                )


def validate_traceable_test_points(
    value: dict[str, Any],
    material: dict[str, Any] | None = None,
    analysis: dict[str, Any] | None = None,
) -> None:
    """Check v2.0 schema, point/assertion identity and references when upstreams are available."""
    errors = list(_validator().iter_errors(value))
    if errors:
        error = errors[0]
        path = ".".join(str(part) for part in error.absolute_path) or "$"
        raise TraceableTestPointsError(f"测试点格式错误: {path} 不符合 {error.validator} 规则")

    point_ids: set[str] = set()
    assertion_ids: set[str] = set()
    for index, point in enumerate(value["testPoints"]):
        pid = point["id"]
        if pid in point_ids:
            raise TraceableTestPointsError("testPoints 标识重复")
        point_ids.add(pid)
        point_blocks = set(point["materialBlockIds"])
        pattern = re.compile(rf"^{re.escape(pid)}\.a[1-9]\d*$")
        for a_index, assertion in enumerate(point["assertions"]):
            aid = assertion["id"]
            if aid in assertion_ids:
                raise TraceableTestPointsError(f"assertions 标识重复: {aid}")
            if not pattern.fullmatch(aid):
                raise TraceableTestPointsError(
                    f"testPoints[{index}].assertions[{a_index}] 编号须匹配 {pid}.a<序号>"
                )
            assertion_ids.add(aid)
            if not set(assertion["materialBlockIds"]) <= point_blocks:
                raise TraceableTestPointsError(
                    f"断言 {aid} 的 materialBlockIds 必须包含于所属测试点 {pid}"
                )
            if "reviewReason" in assertion and not assertion.get("needsReview"):
                raise TraceableTestPointsError(f"断言 {aid} 的复核原因必须对应待复核标记")
            if "exclusionReason" in assertion and assertion.get("needsReview"):
                raise TraceableTestPointsError(f"已排除断言 {aid} 不能同时标记待复核")

    issues = value.get("reviewIssues", [])
    if value["reviewStatus"] == "independent_reviewed" and issues:
        raise TraceableTestPointsError("独立审查通过的产物不能包含未解决问题")

    if material is not None:
        validate_executable_sources(value["testPoints"], material)

    for issue in issues:
        target_type = issue["targetType"]
        target = issue["targetId"]
        if target_type == "missing":
            if target is not None or issue["kind"] != "missing":
                raise TraceableTestPointsError("审查遗漏问题目标无效")
        elif target_type == "testPoint":
            if target not in point_ids or issue["kind"] == "missing":
                raise TraceableTestPointsError("审查问题引用了不存在的测试点")
        elif target_type == "assertion":
            if target not in assertion_ids or issue["kind"] == "missing":
                raise TraceableTestPointsError("审查问题引用了不存在的断言")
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
    for group in ("testPoints", "reviewIssues"):
        for index, entry in enumerate(value.get(group, [])):
            for field, (source, collection) in targets.items():
                if source is not None:
                    valid = {item["id"] for item in source.get(collection, [])}
                    if not set(entry[field]) <= valid:
                        raise TraceableTestPointsError(
                            f"{group}[{index}].{field} 引用了不存在的标识"
                        )
