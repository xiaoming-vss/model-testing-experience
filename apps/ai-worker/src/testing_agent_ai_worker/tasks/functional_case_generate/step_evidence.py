"""Resolve acceptance assertions only against final, platform-issued case identities."""

from collections import defaultdict
from typing import Any

from testing_agent_ai_worker.tasks.runtime_json import ModelContractError


def point_assertions(artifact: dict) -> list[dict]:
    return [dict(a, pointId=p["id"]) for p in artifact["testPoints"] for a in p["assertions"]]


def evidence_row(assertion: dict, links: list[dict]) -> dict:
    return {
        "assertionId": assertion["id"],
        "evidence": links,
        **{
            k: assertion[k]
            for k in ("pointId", "check", "materialBlockIds", "exclusionReason", "reviewReason")
            if k in assertion
        },
    }


def target_assertions(targets: list[dict]) -> dict[str, set[str]]:
    return {t["id"]: {g["id"] for g in t.get("assertions", [])} for t in targets}


def check_steps(cases: list[dict], allowed: dict[str, set[str]]) -> None:
    """Every assigned condition must have an in-bounds, same-target step pair."""
    found = set()
    for case in cases:
        owned = allowed[case["generationTargetId"]]
        for key, step in case.get("assertionSteps", {}).items():
            if key not in owned:
                raise ModelContractError(f"{key} 不属于本用例生成目标，请按目标 assertions 分配")
            if type(step) is not int or not 1 <= step <= min(
                len(case["test_steps"]), len(case["expected_results"])
            ):
                raise ModelContractError(f"{key} 的步骤和同号预期必须存在，序号从 1 开始")
            found.add(key)
    missing = set().union(*allowed.values()) - found
    if missing:
        raise ModelContractError("以下断言缺少 assertionSteps 关联：" + "、".join(sorted(missing)))


def missing_triggers(inputs: dict, steps: list[int]) -> list[dict]:
    """A result-only step cannot prove a transition which was never performed."""
    cases = inputs["cases"]
    if len(steps) != len(cases):
        raise ModelContractError("triggerSteps 必须与本批 cases 逐条同序对应")
    issues = []
    for case, step in zip(cases, steps, strict=True):
        if not 0 <= step <= len(case["test_steps"]):
            raise ModelContractError("触发步骤编号越界")
        if step:
            continue
        issues.append(
            dict(
                kind="unmet_target",
                caseIds=[case["case_id"]],
                testPointIds=[
                    r["pointId"] for r in case["sourcePoints"] if r["stage"] == "case_names"
                ],
                materialBlockIds=[],
                materialQuestionIds=[],
                testObjectIds=[],
                impactAreaIds=[],
                riskIds=[],
                scopeQuestionIds=[],
                issue="缺少目标在本用例内的实际触发或触发后的观察：" + case["case_title"],
                impact="仅凭准备数据或最终读值无法证明目标路径",
                suggestion="本用例的 triggerSteps 为 0。",
            )
        )
    return issues


def missing_checks(inputs: dict, verified: list[str]) -> list[dict]:
    """Unverified links become actionable repair requests, never assumed coverage."""
    checks = {g["id"]: g for t in inputs["targets"] for g in t.get("assertions", [])}
    if len(set(verified)) != len(verified) or not set(verified) <= checks.keys():
        raise ModelContractError("verifiedAssertions 只能列本批已核对的断言编号，且不可重复")
    issues = []
    for key in sorted(checks.keys() - set(verified)):
        g = checks[key]
        cases = [c["case_id"] for c in inputs["cases"] if key in c.get("assertionSteps", {})]
        issues.append(
            {
                "kind": "unmet_target",
                "caseIds": cases,
                "testPointIds": [g["pointId"]],
                "materialBlockIds": g["materialBlockIds"],
                "materialQuestionIds": [],
                "testObjectIds": [],
                "impactAreaIds": [],
                "riskIds": [],
                "scopeQuestionIds": [],
                "issue": f"{key} 未通过步骤核对：{g['check']}",
                "impact": "现有步骤不足以确认该项结果",
                "suggestion": "verifiedAssertions 中缺少该条件。",
            }
        )
    return issues


def ensure_step_ids(case: dict) -> list[str]:
    count = len(case["test_steps"])
    ids = case.setdefault("stepIds", [f"S{i + 1}" for i in range(count)])
    if (
        not isinstance(ids, list)
        or len(ids) != count
        or not all(isinstance(key, str) and key.strip() for key in ids)
        or len(set(ids)) != count
    ):
        raise ModelContractError("stepIds 必须非空、唯一且与操作步骤一一对应")
    return ids


def build_evidence(
    assertions: list[dict], cases: list[dict], findings: list[dict], issues: list[dict]
) -> list[dict[str, Any]]:
    """Copy exact step text so stale or renumbered references can be detected."""
    by_id = {g["id"]: g for g in assertions}
    links = defaultdict(list)
    for case in cases:
        ids = ensure_step_ids(case)
        refs = {r["pointId"] for r in case.get("sourcePoints", []) if r["stage"] == "case_names"}
        for key, step in case.pop("assertionSteps", {}).items():
            if (
                key not in by_id
                or by_id[key]["pointId"] not in refs
                or by_id[key].get("exclusionReason")
            ):
                raise ModelContractError("步骤证据与用例来源不一致")
            if not 1 <= step <= min(len(case["test_steps"]), len(case["expected_results"])):
                raise ModelContractError("断言引用越界")
            links[key].append(
                {
                    "caseId": case["case_id"],
                    "step": step,
                    "stepId": ids[step - 1],
                    "action": case["test_steps"][step - 1],
                    "expected": case["expected_results"][step - 1],
                }
            )
    historical: dict[str, str] = {}
    for item in findings:
        if item["decision"] not in {"reuse", "modify"}:
            continue
        owners = {r["pointId"] for r in item["pointRefs"] if r["stage"] == "case_names"}
        for key in item["coveredAssertionIds"]:
            if (
                key not in by_id
                or by_id[key]["pointId"] not in owners
                or by_id[key].get("exclusionReason")
            ):
                raise ModelContractError("历史断言与来源不一致")
            historical.setdefault(key, item["caseId"])
    disputed = {cid for i in issues for cid in i["caseIds"]}
    disputed_points = {pid for issue in issues for pid in issue.get("testPointIds", [])}
    result = []
    for key, assertion in by_id.items():
        row = evidence_row(assertion, links[key])
        if assertion.get("exclusionReason"):
            row["status"] = "excluded"
        elif links[key]:
            row["status"] = (
                "needs_review"
                if assertion.get("needsReview")
                or assertion["pointId"] in disputed_points
                or any(link["caseId"] in disputed for link in links[key])
                else "mapped"
            )
        elif key in historical:
            row.update(status="historical", historicalCaseId=historical[key])
        else:
            raise ModelContractError(f"断言 {key} 缺少步骤证据，不能发布完整覆盖")
        result.append(row)
    return result
