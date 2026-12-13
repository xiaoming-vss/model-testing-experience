"""Deterministic UI surface to element-library mapping."""

import json
from pathlib import Path

from testing_agent.domain.ui_surface_element_plan import (
    SKIP_DUPLICATE,
    SKIP_INVALID_ROUTE,
    SKIP_MISSING,
    SKIP_NO_LOCATOR,
    SKIP_PARAMETERIZED,
    build_import_plan,
    select_plan,
)

FIXTURES = Path(__file__).parent / "fixtures" / "ui_generation"


def surface() -> dict:
    return json.loads((FIXTURES / "surface_import.json").read_text())


def test_maps_pages_locators_and_verification_status() -> None:
    plan = build_import_plan(surface())

    assert [group.route_template for group in plan.groups] == ["/records", "/orders/:id"]
    records, orders = plan.groups
    assert records.name == "记录"
    assert [(item.name, item.locator_type, item.verified) for item in records.elements] == [
        ("记录名称", "test_id", True),
        ("搜索记录", "test_id", False),
        ("保存成功", "test_id", True),
    ]
    assert [(item.name, item.locator_type, item.verified) for item in orders.elements] == [
        ("保存订单", "test_id", False),
        ("取消编辑", "test_id", True),
    ]
    assert records.elements[0].scope == "记录表格"
    assert orders.elements[0].scope == "订单表单"
    assert {(item.control_id, item.reason) for item in records.skipped} == {
        ("record-edit", "ambiguous"),
        ("record-missing", SKIP_MISSING),
        ("record-parameterized", SKIP_PARAMETERIZED),
    }
    assert ("report-empty", SKIP_NO_LOCATOR) in {
        (item.control_id, item.reason) for item in plan.skipped
    }


def test_filters_confirmed_pages_and_keeps_their_skips() -> None:
    plan = build_import_plan(surface())

    selected = select_plan(plan, ["/orders/:id"])

    assert [group.route_template for group in selected.groups] == ["/orders/:id"]
    assert selected.groups[0].skipped == ()
    assert selected.skipped == ()


def test_skips_duplicate_locator_inside_a_group() -> None:
    data = surface()
    duplicate = {
        **data["controls"][1],
        "controlId": "record-search-copy",
        "semanticName": "搜索记录副本",
    }
    data["controls"].append(duplicate)

    plan = build_import_plan(data)

    records = next(group for group in plan.groups if group.route_template == "/records")
    assert [item.name for item in records.elements].count("搜索记录") == 1
    assert any(
        item.control_id == "record-search-copy" and item.reason == SKIP_DUPLICATE
        for item in records.skipped
    )


def test_static_locator_precedes_duplicate_runtime_control() -> None:
    data = surface()
    data["runtimeVerification"]["controls"].append(
        {**data["controls"][1], "runtimeControlId": "runtime-copy"}
    )
    records = build_import_plan(data).groups[0]
    assert not next(item for item in records.elements if item.name == "搜索记录").verified
    assert any(
        item.control_id == "runtime-copy" and item.reason == SKIP_DUPLICATE
        for item in records.skipped
    )


def test_invalid_route_is_skipped_without_a_group() -> None:
    data = surface()
    data["pages"][0]["route"] = "records"

    plan = build_import_plan(data)

    assert "/records" not in {group.route_template for group in plan.groups}
    assert any(
        item.control_id == "record-name" and item.reason == SKIP_INVALID_ROUTE
        for item in plan.skipped
    )


def test_overlong_route_is_not_imported_into_its_truncated_prefix() -> None:
    data = surface()
    valid_route = "/" + "x" * 511
    data["pages"][0].update(route=valid_route + "x", title="")
    data["pages"][1].update(route=valid_route, title="")

    plan = build_import_plan(data)

    group = next(group for group in plan.groups if group.route_template == valid_route)
    assert group.name == valid_route[:120]
    assert {element.name for element in group.elements} == {"保存订单", "取消编辑"}
    assert any(
        item.control_id == "record-name" and item.reason == SKIP_INVALID_ROUTE
        for item in plan.skipped
    )
