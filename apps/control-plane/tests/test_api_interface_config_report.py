"""Read-only match report projection for the interface configuration stage."""

from typing import Any

from testing_agent.domain.api_interface_config import (
    interface_support_by_action,
    match_report,
    related_interfaces_by_action,
)


def catalog_row(identifier: str, method: str = "POST", path: str = "/orders") -> dict[str, Any]:
    return {
        "interfaceId": identifier,
        "recordVersion": 3,
        "definitionDigest": f"digest-{identifier}",
        "name": f"接口 {identifier}",
        "method": method,
        "path": path,
        "fullPath": f"/api{path}",
        "softwareRepositoryName": "订单服务",
    }


def assessment(
    identifier: str,
    fit: str = "semantic",
    *,
    evidence_ids: list[str] | None = None,
    differences: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "candidateRef": {"interfaceId": identifier, "recordVersion": 3},
        "fit": fit,
        "evidenceIds": ["ev"] if evidence_ids is None else evidence_ids,
        "differences": [
            {"dimension": "business_identity", "judgment": "supports", "note": "业务一致"}
        ]
        if differences is None
        else differences,
    }


def frozen_result() -> dict[str, Any]:
    return {
        "evidence": [
            {
                "evidenceId": "ev",
                "sourceBlockId": "B1",
                "locator": "第1段",
                "quote": "提交订单 POST /orders",
            },
            {
                "evidenceId": "ev2",
                "sourceBlockId": "B2",
                "locator": "第3段 · 表格 2",
                "quote": "导出订单",
            },
            {"evidenceId": "ev3", "sourceBlockId": "B3", "locator": "第4段", "quote": "重试导出"},
        ],
        "scenarios": [
            {
                "scenarioId": "order",
                "title": "订单",
                "sourceBlockIds": ["B1", "B2"],
                "actions": [
                    {
                        "actionId": "create",
                        "order": 1,
                        "verb": "创建",
                        "object": "订单",
                        "required": True,
                        "sourceBlockIds": ["B1"],
                        "references": [
                            {
                                "kind": "method_path",
                                "method": "POST",
                                "path": "/orders",
                                "evidenceId": "ev",
                            }
                        ],
                    },
                    {
                        "actionId": "export",
                        "order": 2,
                        "verb": "导出",
                        "object": "订单",
                        "required": False,
                        "sourceBlockIds": ["B2"],
                        "references": [],
                    },
                    {
                        "actionId": "retry",
                        "order": 3,
                        "verb": "重试",
                        "object": "导出",
                        "required": False,
                        "sourceBlockIds": ["B3"],
                        "references": [],
                    },
                    {
                        "actionId": "detail",
                        "order": 4,
                        "verb": "查询",
                        "object": "订单详情",
                        "required": False,
                        "sourceBlockIds": ["B1"],
                        "references": [],
                    },
                    {
                        "actionId": "cancel",
                        "order": 5,
                        "verb": "取消",
                        "object": "订单",
                        "required": False,
                        "sourceBlockIds": ["B1"],
                        "references": [],
                    },
                    {
                        "actionId": "archive",
                        "order": 6,
                        "verb": "归档",
                        "object": "订单",
                        "required": False,
                        "sourceBlockIds": ["B1"],
                        "references": [],
                    },
                ],
            }
        ],
        "actionMatches": [
            {
                "actionId": "create",
                "assessmentIds": [],
                "unresolved": [],
                "assessments": [
                    assessment("orders-create", "direct", evidence_ids=["ev"]),
                    assessment(
                        "orders-conflict",
                        "semantic",
                        differences=[
                            {"dimension": "method", "judgment": "conflicts", "note": "方法冲突"}
                        ],
                    ),
                ],
            },
            {
                "actionId": "export",
                "unresolved": [],
                "assessments": [
                    assessment("orders-export", "semantic", evidence_ids=["ev2"]),
                    assessment(
                        "orders-name-only",
                        "semantic",
                        evidence_ids=["ev2"],
                        differences=[
                            {"dimension": "name", "judgment": "supports", "note": "名称一致"}
                        ],
                    ),
                    assessment("orders-possible", "possible", evidence_ids=["ev2"]),
                ],
            },
            {
                "actionId": "retry",
                "unresolved": [{"code": "limit_reached", "detail": "超过 20 条"}],
                "assessments": [],
            },
            {
                "actionId": "detail",
                "unresolved": [{"code": "direct_reference_unresolved", "detail": "接口不存在"}],
                "assessments": [],
            },
            {
                "actionId": "cancel",
                "unresolved": [],
                "assessments": [assessment("orders-cancel", "semantic")],
            },
            {
                "actionId": "archive",
                "unresolved": [],
                "assessments": [],
            },
        ],
        "coverageGaps": [
            {
                "code": "unmatched",
                "scenarioId": "order",
                "actionId": "archive",
                "evidenceIds": ["ev"],
                "detail": "没有给出归档接口",
            }
        ],
    }


def catalog() -> list[dict[str, Any]]:
    return [
        catalog_row("orders-create"),
        catalog_row("orders-export", "GET", "/orders/export"),
        catalog_row("orders-name-only", "GET", "/orders/export"),
        catalog_row("orders-possible", "GET", "/orders/export"),
        catalog_row("orders-cancel", "DELETE", "/orders/{id}"),
        catalog_row("orders-conflict", "GET", "/orders/{id}"),
    ]


def item(*, available: bool = True, digest: str = "digest-orders-create") -> dict[str, Any]:
    return {"available": available, "record_version": 3, "definition_digest": digest}


def test_support_rule_matches_publish_projection() -> None:
    support, unresolved = interface_support_by_action(frozen_result(), catalog())
    related, related_unresolved = related_interfaces_by_action(frozen_result(), catalog())
    assert {action: set(roles) for action, roles in support.items()} == related
    assert unresolved is related_unresolved is True


def test_report_covers_direct_and_semantic_actions() -> None:
    report = match_report(
        frozen_result(),
        catalog(),
        ["orders-create", "orders-export"],
        [],
        {
            "orders-create": item(),
            "orders-export": item(digest="digest-orders-export"),
            "orders-possible": item(digest="digest-orders-possible"),
            "orders-cancel": item(available=False, digest="digest-orders-cancel"),
            "orders-archive": item(),
        },
    )
    create, export = report.actions[0], report.actions[1]
    assert (create.action_id, create.order, create.verb, create.object) == (
        "create",
        1,
        "创建",
        "订单",
    )
    assert create.coverage[0].interface_id == "orders-create"
    assert create.coverage[0].fit == "direct"
    assert create.coverage[0].quotes[0].locator == "第1段"
    assert create.coverage[0].quotes[0].quote == "提交订单 POST /orders"
    assert create.material[0].locator == "第1段"
    assert create.reason_code is None and create.reason_detail is None

    assert [entry.interface_id for entry in export.coverage] == ["orders-export"]
    assert export.coverage[0].fit == "semantic"
    assert export.coverage[0].fields[0].dimension == "business_identity"
    assert [entry.interface_id for entry in export.candidates] == ["orders-possible"]
    assert export.candidates[0].fit == "possible"
    assert "reasonCode" not in export.model_dump(by_alias=True, exclude_none=True)
    assert [action.action_id for action in report.actions] == [
        "create",
        "export",
        "retry",
        "detail",
        "cancel",
        "archive",
    ]


def test_report_explains_uncovered_actions() -> None:
    report = match_report(
        frozen_result(),
        catalog(),
        ["orders-create", "orders-export"],
        [],
        {
            "orders-create": item(),
            "orders-export": item(digest="digest-orders-export"),
            "orders-possible": item(digest="digest-orders-possible"),
            "orders-cancel": item(available=False, digest="digest-orders-cancel"),
        },
    )
    by_id = {action.action_id: action for action in report.actions}
    assert by_id["retry"].reason_code == "search_incomplete"
    assert by_id["detail"].reason_code == "direct_reference_unresolved"
    assert by_id["cancel"].reason_code == "interface_unavailable"
    assert by_id["archive"].reason_code == "unmatched"
    assert by_id["archive"].reason_detail == "材料只描述了动作，没有给出可核对的接口或路径。"
    assert by_id["archive"].material[0].locator == "第1段"
    assert by_id["archive"].material[0].quote == "提交订单 POST /orders"


def test_report_distinguishes_excluded_and_not_selected_candidates() -> None:
    items = {
        "orders-create": item(),
        "orders-export": item(digest="digest-orders-export"),
        "orders-possible": item(digest="digest-orders-possible"),
        "orders-cancel": item(available=False, digest="digest-orders-cancel"),
    }
    unselected = match_report(
        frozen_result(),
        catalog(),
        ["orders-create", "orders-export", "orders-cancel"],
        [],
        items,
    )
    export = {action.action_id: action for action in unselected.actions}["export"]
    assert [entry.interface_id for entry in export.candidates] == ["orders-possible"]

    excluded = match_report(
        frozen_result(),
        catalog(),
        ["orders-create", "orders-export", "orders-cancel"],
        ["orders-possible"],
        items,
    )
    export = {action.action_id: action for action in excluded.actions}["export"]
    assert export.candidates == []
    assert [entry.interface_id for entry in export.coverage] == ["orders-export"]


def test_report_keeps_version_drift_visible() -> None:
    report = match_report(
        frozen_result(),
        catalog(),
        ["orders-create"],
        [],
        {"orders-create": item(digest="newer-digest")},
    )
    create = report.actions[0]
    assert create.coverage[0].version_changed is True


def test_extracted_support_rule_keeps_automatic_membership_identical() -> None:
    result, rows = frozen_result(), catalog()
    support, unresolved = interface_support_by_action(result, rows)
    automatic, automatic_unresolved = related_interfaces_by_action(result, rows)
    assert {action: set(roles) for action, roles in support.items()} == automatic
    assert unresolved is automatic_unresolved
