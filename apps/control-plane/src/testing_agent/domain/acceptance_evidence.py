"""Check design-time step links against frozen acceptance criteria."""

from typing import Any


def validate_evidence(
    result: dict[str, Any], criteria: list[dict[str, Any]], *, editing: bool = False
) -> None:
    """Reject dangling evidence. A manual text change requires a fresh review."""
    cases = {c["case_id"]: c for c in result["cases"]}
    if len(cases) != len(result["cases"]) or not all(cases):
        raise ValueError("用例标识缺失或重复")
    rows = result.get("acceptanceEvidence")
    if not isinstance(rows, list) or len(rows) != len(criteria):
        raise ValueError("验收条件与冻结版本不一致")
    seen = set()
    by_id = {c["id"]: c for c in criteria}
    for row in rows:
        key = row["id"]
        if key in seen or key not in by_id:
            raise ValueError("验收条件标识重复或未知")
        seen.add(key)
        goal = by_id[key]
        if {
            k: v for k, v in row.items() if k not in {"status", "evidence", "historicalCaseId"}
        } != goal:
            raise ValueError("验收条件内容与冻结版本不一致")
        evidence = row["evidence"]
        if not isinstance(evidence, list):
            raise ValueError("步骤证据须为数组")
        if "exclusionReason" in goal:
            if row["status"] != "excluded" or evidence:
                raise ValueError("已排除条件不能计入覆盖")
            continue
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
        if row["status"] not in {"mapped", "needs_review"} or not evidence:
            raise ValueError("验收条件缺少步骤证据")
        pairs = set()
        for number, link in enumerate(evidence, 1):
            if (
                link["assertionId"] != f"{key}.{number}"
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
                if not editing:
                    raise ValueError("验收条件证据与当前步骤不符")
                link.update(action=action, expected=expected)
                row["status"] = "needs_review"
