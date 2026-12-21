"""Check design-time step links against frozen test point assertions."""

from typing import Any


def validate_step_ids(case: dict[str, Any]) -> None:
    if "stepIds" not in case:
        return
    ids = case["stepIds"]
    if (
        not isinstance(ids, list)
        or not isinstance(case.get("test_steps"), list)
        or len(ids) != len(case["test_steps"])
        or not all(isinstance(key, str) and key.strip() for key in ids)
        or len(set(ids)) != len(ids)
    ):
        raise ValueError("stepIds 必须非空、唯一且与操作步骤一一对应")


def _relocate(link: dict, case: dict, prior: dict) -> bool:
    """Return False when a deleted step no longer has a safe binding."""
    actions, results = case["test_steps"], case["expected_results"]
    original = (prior["action"], prior["expected"])
    step = link["step"]
    key = prior.get("stepId", link.get("stepId"))
    if "stepId" in prior or "stepId" in link:
        if not isinstance(key, str) or not key.strip():
            raise ValueError("步骤标识无效")
        if key not in case.get("stepIds", []):
            return False
        step = case["stepIds"].index(key) + 1
        link["stepId"] = key
        if (actions[step - 1], results[step - 1]) != original:
            link["reviewReason"] = "绑定步骤的操作或预期已修改，请复核断言"
    elif not 1 <= step <= len(actions) or (actions[step - 1], results[step - 1]) != original:
        matches = [
            i for i, pair in enumerate(zip(actions, results, strict=True), 1) if pair == original
        ]
        if len(matches) == 1:
            step = matches[0]
        elif not 1 <= step <= len(actions):
            return False
        else:
            link["reviewReason"] = "步骤重排或改写后无法自动确认原绑定步骤，请人工复核"
    link.update(step=step, action=actions[step - 1], expected=results[step - 1])
    return True


def _edit_links(row: dict, cases: dict, old: dict, removed_cases: set[str]) -> None:
    prior = old.get("evidence", [])
    deleted = {e["caseId"] for e in prior} & removed_cases
    kept = []
    lost_step = not any(link.get("rebind") is True for link in row["evidence"]) and any(
        e["caseId"] in cases
        and "stepId" in e
        and e["stepId"] not in cases[e["caseId"]].get("stepIds", [])
        for e in prior
    )
    for link in row["evidence"]:
        cid = link["caseId"]
        if cid in deleted:
            continue
        case = cases[cid]
        candidates = [e for e in prior if e["caseId"] == cid]
        original = next(
            (
                e
                for e in candidates
                if e.get("stepId", e["step"]) == link.get("stepId", link["step"])
            ),
            None,
        )
        if original is None and len(candidates) == 1:
            original = candidates[0]
        if type(link["step"]) is not int or len(case["test_steps"]) != len(
            case["expected_results"]
        ):
            raise ValueError("步骤与预期不匹配")
        if link.pop("rebind", False) is True:
            # Explicit human selection is checked verbatim by the strict pass below.
            if not link.get("stepId"):
                raise ValueError("重新绑定须指定步骤标识")
        elif not _relocate(link, case, original or link):
            lost_step = True
            continue
        if link.get("reviewReason"):
            row["status"] = "needs_review"
        kept.append(link)
    if lost_step:
        row.update(status="needs_review", reviewReason="原绑定步骤已删除或无法定位，请重新核对证据")
    elif deleted and not kept and all(e["caseId"] in deleted for e in prior):
        row.update(status="excluded", exclusionReason="人工删除用例 " + "、".join(sorted(deleted)))
        row.pop("reviewReason", None)
    row["evidence"] = kept


def _has_historical_source(row: dict, findings: list[dict]) -> bool:
    case_id = row.get("historicalCaseId")
    return (
        isinstance(case_id, str)
        and bool(case_id.strip())
        and any(
            item["caseId"] == case_id
            and item["decision"] in {"reuse", "modify"}
            and isinstance(item.get("coveredAssertionIds"), list)
            and row["assertionId"] in item["coveredAssertionIds"]
            and any(
                ref["stage"] == "case_names" and ref["pointId"] == row["pointId"]
                for ref in item["pointRefs"]
            )
            for item in findings
        )
    )


def _validate_links(evidence: list[dict], *, editing: bool) -> None:
    if not isinstance(evidence, list):
        raise ValueError("步骤证据须为数组")
    required = {"caseId", "step", "action", "expected"}
    for link in evidence:
        if (
            not isinstance(link, dict)
            or not required <= link.keys()
            or link.keys() - required - {"stepId", "reviewReason", "rebind"}
        ):
            raise ValueError("步骤证据字段无效")
        if "rebind" in link and (not editing or link["rebind"] is not True):
            raise ValueError("仅人工编辑时可显式重新绑定步骤")
        if "reviewReason" in link and (
            not isinstance(link["reviewReason"], str) or not link["reviewReason"].strip()
        ):
            raise ValueError("步骤复核原因不能为空")


def _validate_steps(row: dict, cases: dict) -> None:
    pairs = set()
    for link in row["evidence"]:
        if link.get("reviewReason") and row["status"] != "needs_review":
            raise ValueError("未解决的断言必须标记待复核")
        case = cases[link["caseId"]]
        step = link["step"]
        if (
            not isinstance(case["test_steps"], list)
            or not isinstance(case["expected_results"], list)
            or type(step) is not int
            or not 1 <= step <= len(case["test_steps"])
            or len(case["test_steps"]) != len(case["expected_results"])
            or (
                "stepId" in link
                and ("stepIds" not in case or case["stepIds"][step - 1] != link["stepId"])
            )
        ):
            raise ValueError("断言引用的操作或同号预期不存在")
        pair = (link["caseId"], step)
        if pair in pairs or not any(
            r["stage"] == "case_names" and r["pointId"] == row["pointId"]
            for r in case["sourcePoints"]
        ):
            raise ValueError("断言证据重复或测试点来源不匹配")
        pairs.add(pair)
        action = case["test_steps"][step - 1]
        expected = case["expected_results"][step - 1]
        if not all(isinstance(v, str) and v.strip() for v in (action, expected)):
            raise ValueError("操作和预期不能为空")
        if (link["action"], link["expected"]) != (action, expected):
            raise ValueError("断言证据与当前步骤不符")


def validate_evidence(
    result: dict[str, Any],
    points: list[dict[str, Any]],
    *,
    editing: bool = False,
    previous: dict[str, Any] | None = None,
) -> None:
    """Validate generated evidence strictly. Reconcile edits against the saved candidate."""
    cases = {c["case_id"]: c for c in result["cases"]}
    if len(cases) != len(result["cases"]) or not all(cases):
        raise ValueError("用例标识缺失或重复")
    for case in cases.values():
        validate_step_ids(case)
    frozen = {(a["id"], p["id"]): a for p in points for a in p["assertions"]}
    rows = result.get("assertionEvidence")
    if not isinstance(rows, list) or len(rows) != len(frozen):
        raise ValueError("断言与冻结版本不一致")
    previous = previous or {}
    old_rows = {(r["assertionId"], r["pointId"]): r for r in previous.get("assertionEvidence", [])}
    removed_cases = {c["case_id"] for c in previous.get("cases", [])} - cases.keys()
    for row in rows:
        if not isinstance(row, dict) or not {"status", "evidence"} <= row.keys():
            raise ValueError("断言证据缺少状态或步骤列表")
        key = row.get("assertionId"), row.get("pointId")
        assertion = frozen.pop(key, None)
        if assertion is None:
            raise ValueError("断言标识重复或未知")
        if (
            row.get("check") != assertion["check"]
            or row.get("materialBlockIds") != assertion["materialBlockIds"]
            or row.keys()
            - {
                "assertionId",
                "pointId",
                "check",
                "materialBlockIds",
                "status",
                "evidence",
                "historicalCaseId",
                "exclusionReason",
                "reviewReason",
            }
        ):
            raise ValueError("断言内容与冻结版本不一致")
        if "reviewReason" in row and (
            not isinstance(row["reviewReason"], str) or not row["reviewReason"].strip()
        ):
            raise ValueError("断言复核原因不能为空")
        if row["status"] != "historical" and "historicalCaseId" in row:
            raise ValueError("非历史断言不能带历史用例编号")
        if row["status"] in {"mapped", "historical"} and (
            row.get("reviewReason") or assertion.get("needsReview")
        ):
            raise ValueError("待复核断言不得计为覆盖")
        _validate_links(row["evidence"], editing=editing)
        if "exclusionReason" in assertion and (
            row["status"] != "excluded"
            or row.get("exclusionReason") != assertion["exclusionReason"]
        ):
            raise ValueError("上游排除原因不可更改")
        if editing and row["status"] in {"mapped", "needs_review"}:
            _edit_links(row, cases, old_rows.get(key, {}), removed_cases)
        evidence = row["evidence"]
        if row["status"] == "excluded":
            reason = row.get("exclusionReason")
            if evidence or not isinstance(reason, str) or not reason.strip():
                raise ValueError("已排除断言须注明原因且不能计入覆盖")
            continue
        if "exclusionReason" in row:
            raise ValueError("未排除断言不能带排除原因")
        if row["status"] == "pending":
            if evidence:
                raise ValueError("待确认断言不能计入覆盖")
            continue
        if row["status"] == "historical":
            if evidence or not _has_historical_source(
                row, result.get("historicalCaseFindings", [])
            ):
                raise ValueError("历史断言没有对应的核验依据")
            continue
        if (
            editing
            and row["status"] == "needs_review"
            and not evidence
            and isinstance(row.get("reviewReason"), str)
            and row["reviewReason"].strip()
        ):
            continue
        if row["status"] not in {"mapped", "needs_review"} or not evidence:
            raise ValueError("断言缺少步骤证据")
        _validate_steps(row, cases)
