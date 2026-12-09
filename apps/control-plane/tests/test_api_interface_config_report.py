"""Read-only match report projection for the interface configuration stage."""

from typing import Any

from testing_agent.domain.api_interface_config import (
    interface_support_by_action,
    match_report,
)
from testing_agent.schemas.api_interface_config import (
    InterfaceConfigMatchReport,
    MatchReportAction,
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
                "unresolved": [{"code": "limit_reached", "detail": "超过 20 条"}],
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


def item(
    *, available: bool = True, digest: str = "digest-orders-create", version: int = 3
) -> dict[str, Any]:
    return {"available": available, "record_version": version, "definition_digest": digest}


def by_id(report: InterfaceConfigMatchReport) -> dict[str, MatchReportAction]:
    return {action.action_id: action for action in report.actions}


def build_report(
    interface_ids: list[str],
    excluded_ids: list[str],
    items: dict[str, dict[str, Any]],
) -> InterfaceConfigMatchReport:
    result, rows = frozen_result(), catalog()
    support, unresolved_actions = interface_support_by_action(result, rows)
    return match_report(
        result, rows, interface_ids, excluded_ids, items, support, unresolved_actions
    )


def test_support_rule_assigns_direct_semantic_and_possible_roles() -> None:
    support, unresolved_actions = interface_support_by_action(frozen_result(), catalog())
    assert support == {
        "create": {"orders-create": "direct"},
        "export": {"orders-export": "semantic", "orders-possible": "possible"},
        "retry": {},
        "detail": {},
        "cancel": {"orders-cancel": "semantic"},
        "archive": {},
    }
    assert unresolved_actions == {"detail"}


def test_publish_membership_takes_only_role_backed_interfaces() -> None:
    support, unresolved_actions = interface_support_by_action(frozen_result(), catalog())
    related = set().union(*support.values())
    assert related == {"orders-create", "orders-export", "orders-possible", "orders-cancel"}
    assert unresolved_actions == {"detail"}


def test_report_covers_direct_and_semantic_actions() -> None:
    report = build_report(
        ["orders-create", "orders-export"],
        [],
        {
            "orders-create": item(),
            "orders-export": item(digest="digest-orders-export"),
            "orders-possible": item(digest="digest-orders-possible"),
            "orders-name-only": item(digest="digest-orders-name-only"),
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
    # The name-only assessment is not a hit, but it is still a candidate the user can
    # look at; the ready hit is listed first.
    assert [(entry.interface_id, entry.status) for entry in export.candidates] == [
        ("orders-possible", "ready"),
        ("orders-name-only", "needs_choice"),
    ]
    assert export.candidates[0].fit == "possible"
    assert export.candidates[1].fit == "semantic"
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
    report = build_report(
        ["orders-create", "orders-export", "orders-cancel"],
        [],
        {
            "orders-create": item(),
            "orders-export": item(digest="digest-orders-export"),
            "orders-possible": item(digest="digest-orders-possible"),
            "orders-name-only": item(digest="digest-orders-name-only"),
            "orders-cancel": item(available=False, digest="digest-orders-cancel"),
        },
    )
    actions = by_id(report)
    assert actions["retry"].reason_code == "search_incomplete"
    assert actions["detail"].reason_code == "direct_reference_unresolved"
    # A selected interface whose definition vanished is the selection's problem; a hit
    # that no longer resolves in this project is not selectable at all.
    assert actions["cancel"].reason_code == "interface_unavailable"
    assert actions["archive"].reason_code == "unmatched"
    assert actions["archive"].reason_detail == "材料只描述了动作，没有给出可核对的接口或路径。"
    assert actions["archive"].material[0].locator == "第1段"
    assert actions["archive"].material[0].quote == "提交订单 POST /orders"


def test_report_distinguishes_excluded_and_not_selected_candidates() -> None:
    items = {
        "orders-create": item(),
        "orders-export": item(digest="digest-orders-export"),
        "orders-possible": item(digest="digest-orders-possible"),
        "orders-name-only": item(digest="digest-orders-name-only"),
        "orders-cancel": item(available=False, digest="digest-orders-cancel"),
    }
    unselected = by_id(build_report(["orders-create", "orders-cancel"], [], items))["export"]
    assert [entry.interface_id for entry in unselected.candidates] == [
        "orders-export",
        "orders-possible",
        "orders-name-only",
    ]
    assert unselected.reason_code == "not_selected"

    excluded = by_id(
        build_report(
            ["orders-create", "orders-cancel"],
            ["orders-export", "orders-possible"],
            items,
        )
    )["export"]
    assert [(entry.interface_id, entry.status) for entry in excluded.candidates] == [
        ("orders-name-only", "needs_choice")
    ]
    assert excluded.coverage == []
    assert excluded.reason_code == "excluded"
    assert "＋添加接口" in excluded.reason_detail


def test_limit_reached_does_not_hide_removed_or_unselected_covering_interface() -> None:
    create_match = next(
        match for match in frozen_result()["actionMatches"] if match["actionId"] == "create"
    )
    assert [gap["code"] for gap in create_match["unresolved"]] == ["limit_reached"]
    items = {
        "orders-create": item(),
        "orders-cancel": item(available=False, digest="digest-orders-cancel"),
    }
    removed = by_id(build_report([], ["orders-create"], items))["create"]
    assert removed.coverage == []
    assert removed.reason_code == "excluded"
    assert removed.candidates == []
    assert "＋添加接口" in removed.reason_detail

    unselected = by_id(build_report([], [], items))["create"]
    assert unselected.reason_code == "not_selected"
    assert [entry.interface_id for entry in unselected.candidates] == ["orders-create"]

    restored = by_id(build_report(["orders-create"], [], items))["create"]
    assert [entry.interface_id for entry in restored.coverage] == ["orders-create"]
    assert restored.reason_code is None


def test_report_carries_worker_gap_detail_for_uncovered_actions() -> None:
    result = frozen_result()
    result["scenarios"][0]["actions"].append(
        {
            "actionId": "revert",
            "order": 7,
            "verb": "撤回",
            "object": "订单",
            "required": False,
            "sourceBlockIds": ["B2"],
            "references": [],
        }
    )
    result["actionMatches"].append(
        {
            "actionId": "revert",
            "unresolved": [
                {"code": "missing_revert_interface", "detail": "目录中没有撤回订单的接口。"},
                {"code": "limit_reached", "detail": "超过 20 条"},
            ],
            # Matched on the interface name only, so the evidence rule drops it.
            "assessments": [
                assessment(
                    "orders-possible",
                    "semantic",
                    evidence_ids=["ev"],
                    differences=[{"dimension": "name", "judgment": "supports", "note": "名称一致"}],
                )
            ],
        }
    )
    support, unresolved_actions = interface_support_by_action(result, catalog())
    explained = by_id(
        match_report(
            result,
            catalog(),
            ["orders-create", "orders-export", "orders-cancel"],
            [],
            {
                "orders-create": item(),
                "orders-export": item(digest="digest-orders-export"),
                "orders-possible": item(digest="digest-orders-possible"),
            },
            support,
            unresolved_actions,
        )
    )
    assert explained["revert"].reason_code == "search_incomplete"
    assert explained["revert"].reason_detail == (
        "目录中没有撤回订单的接口。另有 1 条候选评估证据不足，需人工判断。"
    )
    # The count only names the candidate the response actually carries.
    assert [(entry.interface_id, entry.status) for entry in explained["revert"].candidates] == [
        ("orders-possible", "needs_choice")
    ]
    assert explained["retry"].reason_detail == "该动作的候选超过单次比较上限，比较范围不完整。"


def test_report_explains_incomplete_repository_search() -> None:
    """An unsearched repository says so instead of blaming the requirement material."""
    result = frozen_result()
    result["scenarios"][0]["actions"].append(
        {
            "actionId": "refund",
            "order": 7,
            "verb": "退款",
            "object": "订单",
            "required": False,
            "sourceBlockIds": ["B2"],
            "references": [],
        }
    )
    result["actionMatches"].append(
        {
            "actionId": "refund",
            "unresolved": [
                {"code": "repository_search_incomplete", "detail": "有冻结仓库未能完整查询"}
            ],
            "assessments": [],
        }
    )
    support, unresolved_actions = interface_support_by_action(result, catalog())
    refund = by_id(match_report(result, catalog(), [], [], {}, support, unresolved_actions))[
        "refund"
    ]
    assert refund.reason_code == "search_incomplete"
    assert refund.reason_detail == "有冻结仓库未能完整查询。"


def test_report_explains_unresolved_material_reference() -> None:
    """A reference that does not close here is not the same as material without one."""
    result = frozen_result()
    result["scenarios"][0]["actions"].append(
        {
            "actionId": "lookup",
            "order": 7,
            "verb": "查询",
            "object": "订单详情",
            "required": False,
            "sourceBlockIds": ["B1"],
            # The quote carries another method and path, so the reference is not closed.
            "references": [
                {"kind": "method_path", "method": "GET", "path": "/orders/{id}", "evidenceId": "ev"}
            ],
        }
    )
    result["actionMatches"].append({"actionId": "lookup", "unresolved": [], "assessments": []})
    support, unresolved_actions = interface_support_by_action(result, catalog())
    assert unresolved_actions == {"detail", "lookup"}
    actions = by_id(match_report(result, catalog(), [], [], {}, support, unresolved_actions))
    assert actions["lookup"].reason_code == "direct_reference_unresolved"
    assert actions["lookup"].reason_detail == (
        "材料引用的接口未在接口库中唯一闭合，无法确定引用目标。"
    )
    assert actions["lookup"].reason_code != "unmatched"


def test_report_keeps_only_proved_field_evidence() -> None:
    """``unknown`` differences are counted, never presented as supporting fields."""
    result = frozen_result()
    result["scenarios"][0]["actions"].append(
        {
            "actionId": "ship",
            "order": 7,
            "verb": "发货",
            "object": "订单",
            "required": False,
            "sourceBlockIds": ["B2"],
            "references": [],
        }
    )
    result["actionMatches"].append(
        {
            "actionId": "ship",
            "unresolved": [],
            "assessments": [
                assessment(
                    "orders-export",
                    "semantic",
                    evidence_ids=["ev2"],
                    differences=[
                        {
                            "dimension": "business_identity",
                            "judgment": "matches",
                            "fieldPath": "/summary/name",
                            "note": "导出订单",
                        },
                        {
                            "dimension": "response_effect",
                            "judgment": "unknown",
                            "note": "摘要未说明响应字段",
                        },
                    ],
                )
            ],
        }
    )
    support, unresolved_actions = interface_support_by_action(result, catalog())
    ship = by_id(
        match_report(
            result,
            catalog(),
            ["orders-export"],
            [],
            {"orders-export": item(digest="digest-orders-export")},
            support,
            unresolved_actions,
        )
    )["ship"]
    assert [(row.dimension, row.judgment) for row in ship.coverage[0].fields] == [
        ("business_identity", "matches")
    ]
    assert ship.coverage[0].unverified_fields == 1
    assert "response_effect" not in {row.dimension for row in ship.coverage[0].fields}


def test_report_does_not_cover_an_action_with_only_unverified_differences() -> None:
    result = frozen_result()
    result["actionMatches"][1]["assessments"] = [
        assessment(
            "orders-export",
            "semantic",
            evidence_ids=["ev2"],
            differences=[
                {"dimension": "response_effect", "judgment": "unknown", "note": "摘要未说明"}
            ],
        )
    ]
    support, unresolved_actions = interface_support_by_action(result, catalog())
    assert support["export"] == {}
    export = by_id(
        match_report(
            result,
            catalog(),
            ["orders-export"],
            [],
            {"orders-export": item(digest="digest-orders-export")},
            support,
            unresolved_actions,
        )
    )["export"]
    assert export.coverage == []


def test_report_keeps_version_drift_visible() -> None:
    report = build_report(
        ["orders-create"],
        [],
        {"orders-create": item(digest="newer-digest")},
    )
    create = report.actions[0]
    assert create.coverage[0].version_changed is True


def test_report_marks_updated_definitions_instead_of_hiding_hits() -> None:
    """A hit whose definition moved must not claim a selectable interface exists."""
    report = build_report(
        [],
        [],
        {"orders-create": item(digest="newer-digest", version=4)},
    )
    create = by_id(report)["create"]
    assert create.reason_code == "version_drift"
    assert create.reason_detail == (
        "命中的接口定义在匹配后已更新，补选会使用当前定义；请确认变更后是否仍覆盖该动作。"
    )
    assert [
        (entry.interface_id, entry.status, entry.record_version, entry.matched_record_version)
        for entry in create.candidates
    ] == [("orders-create", "drifted", 4, 3)]


def test_report_marks_hits_that_no_longer_resolve_in_the_project() -> None:
    """An unreadable hit is not a candidate to select; it needs a binding first."""
    report = build_report([], [], {})
    create = by_id(report)["create"]
    assert create.reason_code == "unbound"
    assert create.reason_detail == "命中的接口未绑定到当前仓库或已从接口库移除，无法直接补选。"
    assert [(entry.interface_id, entry.status) for entry in create.candidates] == [
        ("orders-create", "unbound")
    ]
    dumped = create.candidates[0].model_dump(by_alias=True, exclude_none=True)
    assert "recordVersion" not in dumped and "matchedRecordVersion" not in dumped


def test_report_keeps_insufficient_candidates_visible_and_hides_conflicts() -> None:
    """An assessment the evidence rule dropped is listed, never silently counted."""
    items = {
        "orders-export": item(digest="digest-orders-export"),
        "orders-possible": item(digest="digest-orders-possible"),
        "orders-name-only": item(digest="digest-orders-name-only"),
    }
    # ``orders-name-only`` is already selected, so it is shown as the selected
    # insufficient-evidence assessment instead of being offered for adding again.
    selected = by_id(build_report(["orders-name-only"], [], items))["export"]
    assert selected.reason_code == "not_selected"
    assert selected.reason_detail == (
        "检索到可补选的命中接口，但都不在当前配置选集里。另有 1 条候选评估证据不足，需人工判断。"
    )
    assert [
        (entry.interface_id, entry.status, entry.selected) for entry in selected.candidates
    ] == [
        ("orders-export", "ready", False),
        ("orders-possible", "ready", False),
        ("orders-name-only", "needs_choice", True),
    ]

    # The count matches the listed needs_choice candidates only.
    assert [
        entry.interface_id for entry in selected.candidates if entry.status == "needs_choice"
    ] == ["orders-name-only"]

    # A conflict assessment is evidence against the interface, never a candidate.
    conflicted = by_id(build_report([], [], {}))["create"]
    assert [entry.interface_id for entry in conflicted.candidates] == ["orders-create"]


def test_report_orders_candidates_by_what_the_user_can_do() -> None:
    """Ready hits come before drifted, unbound and insufficient-evidence ones."""
    items = {
        "orders-create": item(),
        "orders-export": item(digest="newer-digest", version=4),
        "orders-possible": item(digest="digest-orders-possible"),
        "orders-name-only": item(digest="digest-orders-name-only"),
    }
    export = by_id(build_report(["orders-create"], [], items))["export"]
    assert [(entry.interface_id, entry.status) for entry in export.candidates] == [
        ("orders-possible", "ready"),
        ("orders-export", "drifted"),
        ("orders-name-only", "needs_choice"),
    ]


def test_truncation_keeps_the_hit_that_explains_the_reason() -> None:
    """An unbound reason must name its hit even when assessments fill the cap."""
    result = frozen_result()
    create_match = next(match for match in result["actionMatches"] if match["actionId"] == "create")
    extras = [f"orders-extra-{index}" for index in range(9)]
    create_match["assessments"].extend(assessment(identifier, "possible") for identifier in extras)
    rows = [
        *catalog(),
        *(
            catalog_row(identifier, "GET", f"/extra/{index}")
            for index, identifier in enumerate(extras)
        ),
    ]
    support, unresolved_actions = interface_support_by_action(result, rows)
    create = by_id(
        match_report(
            result,
            rows,
            [],
            [],
            {identifier: item(digest=f"digest-{identifier}") for identifier in extras},
            support,
            unresolved_actions,
        )
    )["create"]
    assert create.reason_code == "unbound"
    assert len(create.candidates) == 8
    assert (create.candidates[0].interface_id, create.candidates[0].status) == (
        "orders-create",
        "unbound",
    )
    assert all(row.status == "needs_choice" for row in create.candidates[1:])


def test_report_prefers_removal_over_binding_for_an_unreadable_removed_hit() -> None:
    """Removal explains the gap without a candidate, so it must win over unbound."""
    create = by_id(build_report([], ["orders-create"], {"orders-create": item(available=False)}))[
        "create"
    ]
    assert create.reason_code == "excluded"
    assert create.reason_detail == (
        "命中的接口已从配置移除，且当前定义不可读；需要先恢复定义或绑定后再补回该动作。"
    )
    assert create.candidates == []


def test_hit_candidates_outrank_assessment_rows_inside_a_status_class() -> None:
    """A hit must lead its status class even when an assessment has a better fit."""
    result = frozen_result()
    export_match = next(match for match in result["actionMatches"] if match["actionId"] == "export")
    export_match["assessments"].append(assessment("orders-aaa", "semantic", evidence_ids=["ev"]))
    rows = [*catalog(), catalog_row("orders-aaa", "GET", "/aaa")]
    support, unresolved_actions = interface_support_by_action(result, rows)
    export = by_id(match_report(result, rows, [], [], {}, support, unresolved_actions))["export"]
    assert export.reason_code == "unbound"
    # Without the hit-first term, orders-aaa and orders-name-only (semantic, 1) would
    # sort before the possible-fit hit orders-possible (2).
    assert [entry.interface_id for entry in export.candidates] == [
        "orders-export",
        "orders-possible",
        "orders-aaa",
        "orders-name-only",
    ]
