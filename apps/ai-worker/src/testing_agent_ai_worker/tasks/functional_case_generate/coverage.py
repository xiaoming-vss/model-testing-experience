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
        rules
        + "\n【首轮未独立展开的材料及理由，逐项反查。新增项只引用原始块 id，不使用行别名】"
        + json.dumps(reasons, ensure_ascii=False),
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
        rules += (
            "\n【本批负责原文块】"
            + json.dumps(assigned, ensure_ascii=False)
            + (
                "逐块核对原文而非只看摘要。仅为所列块的直接要求生成目标，每组 materialBlockIds 首项必须是本批字典键，含 #行号 时原样填写键，不能用父块替代。后续辅助引用仅用原文真实块 id。"
                "每个负责块必须至少一次作为首项，或放入 nonGoals 对象（键为该块编号，值为无独立目标原因，例如标题、重述、明确排除），不可同时出现。"
                "一个块内所有独立约束和触发都要检查。优先输出简短、直接可测的判据；跨块组合留给独立查漏。"
            )
        )
    rules += (
        "\n逐项核对引用块正文与已确认补充。未确认条目只作待确认提示，禁止逐字验收，仍须核对已确认的展示行为。区分示例与约束、静态展示与动态规则、操作受理与最终生效。"
        "逐一反查材料中的用户补充及每个风险是否能由实际场景检出。核对原文中的外形、相对位置、唯一性、必填呈现、反馈时机和基线。"
        "操作是否准入与成功后影响分开；明确限制特定状态的例外不得泛化，预期应覆盖被拒后数据保持和不受限制时正常路径。"
        "保留原文限定条件和例外，模板占位符不推断替换值。仅有风险猜测的细节不得升为验收条件。"
    )
    if baseline is not None:
        rules += "\n【独立查漏，仅输出新增条件】\n" + json.dumps(baseline, ensure_ascii=False)
        rules += (
            "\n对照正文、约束表、影响范围和原型，从可观察的失败结果倒推遗漏。已有项不重复、不改写。"
            "逐个入口分别试判：仅在某一入口拒绝合法临界值的提交，或仅该入口允许越限，现有检查能发现吗？"
            "上限输入、上限提交成功、保存后重读、超出限制、可选内容清空分别核验，不可被同一个计数或输入判据抵扣。"
            "只检查存在而没检查使用效果的交互、切换或拒绝后的状态、正常路径、既有基线对照、数据变化对独立下游的影响均需逐项反查。"
            "只补有依据且可独立失败的目标，不补被排除的细节。无遗漏时 goals 为空。"
        )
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
