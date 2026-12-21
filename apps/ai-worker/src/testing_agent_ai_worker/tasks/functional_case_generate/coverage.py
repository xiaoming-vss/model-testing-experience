"""Independent requirements inventory and checked coverage accounting."""

import json
from collections.abc import Awaitable, Callable
from functools import partial
from typing import Any

from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .pending_material import pending_blocks
from .review_batches import review_batches
from .review_scope import REFERENCE_FIELDS
from .validation import generate_validated


def _merge_goals(groups: list[dict]) -> dict[str, dict]:
    """Deduplicate exact checks across sources without losing supporting citations."""
    merged = {}
    for group in groups:
        for check in group["checks"]:
            signature = (group["context"], check["action"], check["expected"])
            row = merged.setdefault(
                signature, {"context": group["context"], **check, "materialBlockIds": []}
            )
            row["materialBlockIds"] = list(
                dict.fromkeys(row["materialBlockIds"] + group["materialBlockIds"])
            )
    return {f"G{i}": row for i, row in enumerate(merged.values(), 1)}


def check_source_partition(output: dict, assigned: set[str]) -> None:
    primary = {g["materialBlockIds"][0] for g in output["goals"]}
    skipped = set(output.get("nonGoals", {}))
    if primary & skipped or primary | skipped != assigned:
        mismatch = primary & skipped | ((primary | skipped) ^ assigned)
        raise ModelContractError(
            "每块必须作为首个材料编号产出目标或单独说明无目标原因，不能遗漏、冲突或越组："
            + "、".join(sorted(mismatch))
        )


def _source_units(material: dict) -> dict[str, dict]:
    """Treat list entries and table rows separately, retaining the frozen block identity."""
    ids = {block["id"] for block in material["materialBlocks"]}
    result = {}
    pending = pending_blocks(material)
    for block in material["materialBlocks"]:
        if block["id"] in pending:
            continue
        key = block["id"]
        content = block.get("content", {})
        units = content.get("items") or content.get("rows")
        if not units:
            result[key] = {"id": key}
            continue
        for i, value in enumerate(units, 1):
            alias = f"{key}#{i}"
            while alias in ids or alias in result:
                alias += "#"
            result[alias] = {"id": key, "value": value}
    return result


async def build_inventory(
    rules: str, material: dict, scope: dict, generate: Callable[[str, str], Awaitable[Any]]
) -> dict[str, dict]:
    """Allocate each source once; verify omissions independently with the full context."""
    units = _source_units(material)
    ids = list(units)
    size = 16

    async def collect(start: int) -> dict:
        assigned = {k: units[k] for k in ids[start : start + size]}
        phase = "inventory" if not start else f"inventory-{start}"
        return await _inventory(rules, material, scope, partial(generate, phase), assigned=assigned)

    batches = await review_batches(range(0, len(ids), size), collect)
    groups = [g for b in batches for g in b["goals"]]
    reasons = {
        k: {**units[k], "reason": v} for b in batches for k, v in b.get("nonGoals", {}).items()
    }
    for g in groups:
        primary, *other = g["materialBlockIds"]
        g["materialBlockIds"] = [units[primary]["id"], *other]
    baseline = _merge_goals(groups)
    extra = await _inventory(
        rules + "\n【首轮未展开材料】" + json.dumps(reasons, ensure_ascii=False),
        material,
        scope,
        partial(generate, "gaps"),
        baseline=baseline,
    )
    pending = pending_blocks(material)
    return _merge_goals(
        [g for g in [*groups, *extra["goals"]] if not set(g["materialBlockIds"]) <= pending]
    )


async def _inventory(
    rules: str,
    material: dict,
    scope: dict,
    generate: Callable[[str], Awaitable[Any]],
    *,
    baseline: dict[str, dict] | None = None,
    assigned: dict[str, dict] | None = None,
) -> dict:
    """Derive evidence-backed goals without exposing the draft to the analyst."""
    blocks = {item["id"] for item in material["materialBlocks"]}

    def check(output: dict) -> None:
        for goal in output["goals"]:
            refs = goal["materialBlockIds"]
            if not set(refs[1:] if assigned is not None else refs) <= blocks:
                raise ModelContractError("覆盖清单引用了不存在的材料块")

        if assigned is not None:
            check_source_partition(output, set(assigned))

    if assigned is not None:
        rules += "\n【本批负责原文块】\n" + json.dumps(assigned, ensure_ascii=False)
    if baseline is not None:
        rules += "\n【首轮覆盖清单】\n" + json.dumps(baseline, ensure_ascii=False)
    text = await generate_validated(
        stage="source_inventory" if assigned is not None else "coverage_inventory",
        inputs=rules
        + "\n【冻结材料和范围】\n"
        + json.dumps({"material": material, "scope": scope}, ensure_ascii=False),
        generate=generate,
        post_validate=check,
    )
    return json.loads(text)


def criterion_rows(goals: dict, review: dict) -> list[dict]:
    """Persist only the platform inventory and the last validated mapping."""
    return [
        {
            "id": key,
            **goal,
            "pointIds": review["matches"].get(key, []),
            **({"exclusionReason": review["excluded"][key]} if key in review["excluded"] else {}),
        }
        for key, goal in goals.items()
    ]


def account_for_goals(output: dict, goals: dict[str, dict], points: list[dict]) -> list[dict]:
    """Each goal needs current witnesses, a justified exclusion, or a missing finding."""
    matches, excluded = output["matches"], output["excluded"]
    known = {p["id"] for p in points}
    if set(matches) & set(excluded) or set(matches) | set(excluded) != set(goals):
        raise ModelContractError("清单每个 G 编号须在 matches 或 excluded 中恰好出现一次")
    missing = []
    for key, ids in matches.items():
        if len(set(ids)) != len(ids) or not set(ids) <= known:
            raise ModelContractError("matches 只能使用本轮有效测试点 ID，不得重复")
        if not ids:
            goal = goals[key]
            missing.append(
                {
                    **{field: [] for field in REFERENCE_FIELDS},
                    "kind": "missing",
                    "targetType": "missing",
                    "targetId": None,
                    "issue": "未覆盖："
                    + " / ".join(goal[k] for k in ("context", "action", "expected") if k in goal),
                    "suggestion": "核对引用依据后补齐此目标的必要初态、操作和可观察结果。",
                    "materialBlockIds": list(dict.fromkeys(goal["materialBlockIds"])),
                }
            )
    return missing


def preserve_unaffected(previous: dict, revised: dict, issues: list[dict]) -> None:
    """Only review-targeted points can be deleted or edited by automatic correction."""
    affected = {i["targetId"] for i in issues}
    classifications = [i for i in issues if i["kind"] == "classification"]
    known_modules = {p["module"] for p in previous["testPoints"]}

    def regrouped(old: dict, new: dict | None) -> bool:
        if not classifications or not new or new["module"] not in known_modules:
            return False
        # A classification finding can mention several equivalent module labels.
        # Require both labels in the same finding, and a byte-identical assertion.
        if not any(
            all(
                label in i["issue"] + " " + i["suggestion"]
                for label in (old["module"], new["module"])
            )
            for i in classifications
        ):
            return False
        body = old["name"].removeprefix(f"【{old['module']}】")
        return new == {**old, "module": new["module"], "name": f"【{new['module']}】{body}"}

    current = {p["id"]: p for p in revised["testPoints"]}
    lost = [
        p["id"]
        for p in previous["testPoints"]
        if p["id"] not in affected
        and current.get(p["id"]) != p
        and not regrouped(p, current.get(p["id"]))
    ]
    if lost:
        raise ModelContractError("自动修订须原样保留未被意见指向的测试点：" + "、".join(lost[:15]))


def risk_findings(output: dict, risks: list[dict], points: list[dict]) -> list[dict]:
    """Every current risk needs valid witnesses, an explicit rationale, or a gap."""
    matches, excluded = output["riskMatches"], output["riskExclusions"]
    if set(matches) & set(excluded) or set(matches) | set(excluded) != {r["id"] for r in risks}:
        raise ModelContractError("每项风险只能出现在 riskMatches 或 riskExclusions 之一，不能遗漏")
    known = {p["id"] for p in points}
    missing = []
    for risk in risks:
        key = risk["id"]
        if key in excluded:
            continue
        ids = matches[key]
        if len(ids) != len(set(ids)) or not set(ids) <= known:
            raise ModelContractError("风险引用的测试点无效或重复")
        if not ids:
            missing.append(
                {
                    **{field: [] for field in REFERENCE_FIELDS},
                    "kind": "missing",
                    "targetType": "missing",
                    "targetId": None,
                    "issue": f"本轮风险 {key} 尚无可检出的测试场景",
                    "suggestion": "根据风险及有效需求补充实际触发和可观察结果，不将风险假设写作产品行为。",
                    "riskIds": [key],
                    "materialBlockIds": risk["sourceBlockIds"],
                }
            )
    return missing
