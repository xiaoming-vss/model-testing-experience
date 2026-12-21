"""Check design-time step links against frozen acceptance criteria."""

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
            link["reviewReason"] = "绑定步骤的操作或预期已修改，请复核判据"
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
    prior = {(e["caseId"], e["assertionId"]): e for e in old.get("evidence", [])}
    deleted = {cid for cid, _ in prior if cid in removed_cases}
    kept = []
    lost_step = not any(link.get("rebind") is True for link in row["evidence"]) and any(
        cid in cases and "stepId" in link and link["stepId"] not in cases[cid].get("stepIds", [])
        for (cid, _), link in prior.items()
    )
    for link in row["evidence"]:
        identity = (link["caseId"], link["assertionId"])
        if identity in prior and link["caseId"] in deleted:
            continue
        case = cases[link["caseId"]]
        if type(link["step"]) is not int or len(case["test_steps"]) != len(
            case["expected_results"]
        ):
            raise ValueError("步骤与预期不匹配")
        if link.pop("rebind", False) is True:
            # Explicit human selection is checked verbatim by the strict pass below.
            if not link.get("stepId"):
                raise ValueError("重新绑定须指定步骤标识")
        elif not _relocate(link, case, prior.get(identity, link)):
            lost_step = True
            continue
        if link.get("reviewReason"):
            row["status"] = "needs_review"
        kept.append(link)
    if lost_step:
        row.update(status="needs_review", reviewReason="原绑定步骤已删除或无法定位，请重新核对证据")
    elif deleted and not kept and all(cid in deleted for cid, _ in prior):
        row.update(status="excluded", exclusionReason="人工删除用例 " + "、".join(sorted(deleted)))
        row.pop("reviewReason", None)
    if deleted or lost_step:
        for number, link in enumerate(kept, 1):
            link["assertionId"] = f"{row['id']}.{number}"
        row["evidence"] = kept


def validate_evidence(
    result: dict[str, Any],
    criteria: list[dict[str, Any]],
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
    rows = result.get("acceptanceEvidence")
    if not isinstance(rows, list) or len(rows) != len(criteria):
        raise ValueError("验收条件与冻结版本不一致")
    previous = previous or {}
    old_rows = {r["id"]: r for r in previous.get("acceptanceEvidence", [])}
    removed_cases = {c["case_id"] for c in previous.get("cases", [])} - cases.keys()
    seen = set()
    by_id = {c["id"]: c for c in criteria}
    for row in rows:
        key = row["id"]
        if key in seen or key not in by_id:
            raise ValueError("验收条件标识重复或未知")
        seen.add(key)
        goal = by_id[key]
        fields = {"id", "context", "action", "expected", "materialBlockIds", "pointIds"}
        if any(row.get(k) != goal.get(k) for k in fields) or row.keys() - goal.keys() - {
            "status",
            "evidence",
            "historicalCaseId",
            "exclusionReason",
            "reviewReason",
        }:
            raise ValueError("验收条件内容与冻结版本不一致")
        if not isinstance(row["evidence"], list):
            raise ValueError("步骤证据须为数组")
        if "exclusionReason" in goal and (
            row["status"] != "excluded" or row.get("exclusionReason") != goal["exclusionReason"]
        ):
            raise ValueError("上游排除原因不可更改")
        if editing and row["status"] in {"mapped", "needs_review"}:
            _edit_links(row, cases, old_rows.get(key, {}), removed_cases)
        evidence = row["evidence"]
        if row["status"] == "excluded":
            reason = row.get("exclusionReason")
            if (
                evidence
                or "historicalCaseId" in row
                or not isinstance(reason, str)
                or not reason.strip()
            ):
                raise ValueError("已排除条件须注明原因且不能计入覆盖")
            continue
        if "exclusionReason" in row:
            raise ValueError("未排除条件不能带排除原因")
        if row["status"] == "pending":
            if evidence or "historicalCaseId" in row:
                raise ValueError("待确认条件不能计入覆盖")
            continue
        if row["status"] == "historical":
            if evidence or not any(
                item["caseId"] == row["historicalCaseId"]
                and item["decision"] in {"reuse", "modify"}
                and any(
                    r["stage"] == "case_names" and r["pointId"] in goal["pointIds"]
                    for r in item["pointRefs"]
                )
                for item in result.get("historicalCaseFindings", [])
            ):
                raise ValueError("历史条件没有对应的核验依据")
            continue
        if row["status"] == "mapped" and (row.get("reviewReason") or goal.get("needsReview")):
            raise ValueError("待复核条件不得计为覆盖")
        if (
            editing
            and row["status"] == "needs_review"
            and not evidence
            and isinstance(row.get("reviewReason"), str)
            and row["reviewReason"].strip()
        ):
            continue
        if row["status"] not in {"mapped", "needs_review"} or not evidence:
            raise ValueError("验收条件缺少步骤证据")
        pairs = set()
        for number, link in enumerate(evidence, 1):
            if (
                "rebind" in link
                or link["assertionId"] != f"{key}.{number}"
                or not isinstance(link["assertion"], str)
                or not link["assertion"].strip()
            ):
                raise ValueError("判据编号或内容无效")
            if link.get("reviewReason") and row["status"] != "needs_review":
                raise ValueError("未解决的判据必须标记待复核")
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
                raise ValueError("验收条件引用的操作或同号预期不存在")
            pair = (link["caseId"], step, link["assertion"])
            if pair in pairs or not any(
                r["stage"] == "case_names" and r["pointId"] in goal["pointIds"]
                for r in case["sourcePoints"]
            ):
                raise ValueError("验收条件证据重复或测试点来源不匹配")
            pairs.add(pair)
            action = case["test_steps"][step - 1]
            expected = case["expected_results"][step - 1]
            if not all(isinstance(v, str) and v.strip() for v in (action, expected)):
                raise ValueError("操作和预期不能为空")
            if (link["action"], link["expected"]) != (action, expected):
                raise ValueError("验收条件证据与当前步骤不符")
