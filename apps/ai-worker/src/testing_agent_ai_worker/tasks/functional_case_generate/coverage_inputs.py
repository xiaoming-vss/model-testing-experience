"""Bound supplemental assertions, frozen references and destructive recommendations."""

import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .candidate_order import candidate_ranker
from .historical_proof import history_json, planning_request, prove_ordered
from .prompt_scope import case_view
from .review_batches import review_batches, review_pool
from .validation import OutputValidationError, context, generate_validated

LOGGER = logging.getLogger("testing_agent_ai_worker")
Review = Callable[[str, str], Awaitable[Any]]


async def split_supplements(
    functional: list[dict], supplemental: list[dict], review: Review
) -> list[dict]:
    if not supplemental:
        return []
    goals = {p["ref"]["pointId"]: p for p in functional}
    inputs = {f"S{i}": p for i, p in enumerate(supplemental, 1)}

    def check(value: dict) -> None:
        if value["parts"].keys() != inputs.keys():
            raise ModelContractError("必须逐个拆解所有 S 编号")
        for parts in value["parts"].values():
            if any(p["pointId"] is not None and p["pointId"] not in goals for p in parts):
                raise ModelContractError("仅可引用功能点原编号或 null")
            if len({p["assertion"] for p in parts}) != len(parts):
                raise ModelContractError("同一补测点不可重复断言")

    raw = await generate_validated(
        stage="supplemental_split",
        inputs=planning_request(
            "split",
            json.dumps(
                {
                    "功能点": {k: v["title"] for k, v in goals.items()},
                    "补测点": {k: v["title"] for k, v in inputs.items()},
                },
                ensure_ascii=False,
            ),
        ),
        generate=lambda prompt: review(prompt, "split"),
        post_validate=check,
    )
    residual = []
    for key, parts in json.loads(raw)["parts"].items():
        point = inputs[key]
        for part in parts:
            ref = {**point["ref"], "assertion": part["assertion"]}
            if part["pointId"] is not None:
                goals[part["pointId"]].setdefault("also", []).append(ref)
            else:
                residual.append({**point, "title": part["assertion"], "ref": ref})
    return residual


async def review_retention(findings: list[dict], confirmed: dict, review: Review) -> None:
    pending = [f for f in findings if f["decision"] == "invalidate" and "original" in f]

    async def batch(start: int) -> dict:
        group = {f["id"]: f["original"] for f in pending[start : start + 6]}

        def check(value: dict) -> None:
            if value["decisions"].keys() != group.keys():
                raise ModelContractError("须按原 F 编号逐条返回判定")
            for item in value["decisions"].values():
                if not set(item["evidence"]) <= confirmed.keys() or (
                    not item["hold"] and not item["evidence"]
                ):
                    raise ModelContractError("取消依据必须引用已确认条目的有效编号")

        raw = await generate_validated(
            stage="retention_review",
            inputs=planning_request(
                "retention", json.dumps({"规则": confirmed, "用例": group}, ensure_ascii=False)
            ),
            generate=lambda prompt: review(prompt, f"retention-{start}"),
            post_validate=check,
        )
        return json.loads(raw)["decisions"]

    decisions = {
        k: v
        for result in await review_batches(range(0, len(pending), 6), batch)
        for k, v in result.items()
    }
    for finding in pending:
        verdict = decisions[finding["id"]]
        finding["retentionReview"] = verdict
        if verdict["hold"]:
            finding["decision"] = "needs_confirmation"


def library_findings(cases: list[dict]) -> list[dict]:
    return [
        dict(
            id=f"L{i}",
            caseId=c["caseId"],
            caseSnapshotId=c["caseSnapshotId"],
            decision="reuse",
            origin="current",
            original=c,
            case=c,
            reason="当前需求正式用例的前置条件、操作和预期可承接关联目标。",
        )
        for i, c in enumerate(cases, 1)
    ]


def planning_module(sources: list[dict], group: dict) -> str:
    """Keep the representative's frozen module even if review splits off a supplement."""
    for point in sources:
        if not point["module"] and "impact" not in point:
            raise ModelContractError("功能测试点缺少冻结模块")
    frozen = next((point["module"] for point in sources if point["module"]), None)
    if frozen:
        return frozen
    proposed = group.get("module")
    if not isinstance(proposed, str) or not proposed.strip():
        raise ModelContractError("纯历史补测组须提供非空模块")
    return proposed.strip()


async def verify_matches(
    groups: list[dict],
    points: dict[str, dict],
    findings: dict[str, dict],
    review: Review,
    rules: list | None = None,
) -> list[dict]:
    """Check the proposed owner alongside ranked alternatives before binding a point."""
    blocked = {f["caseId"] for f in findings.values() if f["decision"] == "invalidate"}
    bodies = {
        k: f.get("draft", f["case"])
        for k, f in findings.items()
        if f["caseId"] not in blocked
        and (f["decision"] == "reuse" or (f["decision"] == "modify" and f.get("draft")))
    }
    rank = candidate_ranker(bodies)
    ranked_checks = []
    for group in groups:
        for pid in group["pointIds"]:
            goal = points[pid]
            if any(a.get("needsReview") for a in goal.get("assertions", [])):
                continue
            ranked = rank(
                " ".join(
                    [
                        goal["title"],
                        *(g["check"] for g in goal.get("assertions", [])),
                    ]
                )
            )
            reuse = [k for k in ranked if findings[k]["decision"] == "reuse"]
            drafts = [k for k in ranked if findings[k]["decision"] == "modify"]
            # Keep the planner's nomination even when its wording differs from the point.
            shortlist = {group["findingId"], *reuse[:2], *drafts[:1]}
            candidates = [k for k in reuse + drafts if k in shortlist]
            for idx, key in enumerate(candidates):
                ranked_checks.append((idx, pid if not idx else f"{pid}#{idx}", pid, key))

    # Keep the original priority for each point. Fill the last request with spare
    # alternatives only when doing so costs no extra matching batch.
    ranked_checks.sort(key=lambda item: item[0])
    checks = {label: (pid, key) for _, label, pid, key in ranked_checks}

    async def batch(ids: list[str], start: int) -> dict:
        cases = {key: case_view(bodies[key]) for key in dict.fromkeys(checks[k][1] for k in ids)}
        data = {}
        for k in ids:
            pid, key = checks[k]
            point = points[pid]
            data[k] = {
                "case": key,
                "target": point["title"],
                "entry": point.get("entry", ""),
                "precondition": point.get("precondition", ""),
                "also": [a["assertion"] for a in point.get("also", [])],
                **(
                    {"confirmedCriteria": point["confirmedCriteria"]}
                    if "confirmedCriteria" in point
                    else {}
                ),
            }

        def check(value: dict) -> None:
            keys = [*value["verified"], *value["gaps"]]
            if len(keys) != len(ids) or set(keys) != set(ids):
                raise ModelContractError("核对目标必须逐个覆盖指定的 P 编号")

        raw = await generate_validated(
            stage="target_audit",
            allow_fenced_object=True,
            inputs=planning_request(
                "match",
                (
                    history_json(effectiveDecisions=rules, targets=data, cases=cases)
                    if rules
                    else history_json(targets=data, cases=cases, effectiveDecisions=[])
                ),
            ),
            audit_ids=ids,
            generate=lambda prompt: review(prompt, f"matches-{start}"),
            post_validate=check,
        )
        return json.loads(raw)["gaps"]

    owners = {}
    partial: dict[str, tuple[str, set[int]]] = {}
    pending = list(checks)
    compared = 0
    while pending:
        count = len({checks[k][0] for k in pending})
        end = ((count + 11) // 12) * 12
        current, pending = pending[:end], pending[end:]

        async def isolated(start: int) -> dict:
            ids = current[start : start + 12]
            try:
                return await batch(ids, compared + start)
            except OutputValidationError:
                return dict.fromkeys(ids, "未核实")

        async def prove(prompt: str, phase: str) -> Any:
            return await review(prompt, f"rank-{compared}-{phase}")

        # Stream full batches except for a small final wave. Keep rank and tie-breaking
        # independent of response order, even when balancing the last proofs.
        accepted = []
        async with review_pool() as submit:
            jobs = [(start, submit(isolated, start)) for start in range(0, len(current), 12)]

            async def claims():
                for start, job in jobs:
                    gaps = await job
                    for k in current[start : start + 12]:
                        if k not in gaps:
                            accepted.append(k)
                            pid, owner = checks[k]
                            yield k, (owner, points[pid])

            missing = await prove_ordered(
                claims(),
                bodies,
                rules or [],
                prove,
                submit,
                balance_tail=(
                    not pending
                    and compared > 0
                    and len(current) <= 24
                    and sum(len(points[checks[k][0]].get("assertions", [])) for k in current) <= 56
                ),
            )
        for k in accepted:
            pid, owner = checks[k]
            absent = missing.get(k, set())
            if not absent:
                owners.setdefault(pid, owner)
            elif len(absent) < len(points[pid]["assertions"]) and (
                pid not in partial or len(absent) < len(partial[pid][1])
            ):
                partial[pid] = (owner, absent)
        compared += len(current)
        pending = [k for k in pending if checks[k][0] not in owners]
    execution = context.get()
    LOGGER.info(
        "functional_match_review task_id=%s run_id=%s candidates=%d compared=%d complete=%d",
        execution.task_id if execution else "",
        execution.run_id if execution else "",
        len(checks),
        compared,
        len(owners),
    )
    result = []
    for group in groups:
        module = planning_module([points[pid] for pid in group["pointIds"]], group)
        assigned = {}
        for pid in group["pointIds"]:
            if pid not in owners and pid in partial:
                owner, absent = partial[pid]
                result.append(
                    dict(
                        group,
                        pointIds=[pid],
                        module=points[pid]["module"] or module,
                        findingId=None,
                        partialOwner=owner,
                        remaining=sorted(absent),
                    )
                )
            else:
                assigned.setdefault(owners.get(pid), []).append(pid)
        for owner, members in assigned.items():
            result.append(
                {
                    **group,
                    "pointIds": members,
                    "module": points[members[0]]["module"] or module,
                    "findingId": owner,
                }
            )
    return result


async def reconcile_retirements(findings: list[dict], review: Review) -> None:
    """Conflicting assumptions about the same product block retirement, not execution."""
    pending = [f for f in findings if f["decision"] == "invalidate" and f.get("retentionReview")]
    references = [
        f for f in findings if f.get("draft") or (f["decision"] == "reuse" and f.get("original"))
    ]
    if not pending or not references:
        return

    async def check_batch(start: int) -> dict:
        batch = {f"R{i}": f for i, f in enumerate(pending[start : start + 6], 1)}
        requirement_ids = {f["original"]["requirementId"] for f in batch.values()}
        related = {
            f"A{i}": f
            for i, f in enumerate(references, 1)
            if f["original"]["requirementId"] in requirement_ids
        }
        if not related:
            return {}
        data = {
            "retiring": {
                k: {
                    "original": v["original"],
                    "rule": v.get("rule"),
                    "review": v["retentionReview"],
                }
                for k, v in batch.items()
            },
            "retained": {
                k: {"case": v.get("draft") or v["original"], "rule": v.get("rule")}
                for k, v in related.items()
            },
        }

        def validate(value: dict) -> None:
            ids = value["verified"] + list(value["gaps"])
            if len(ids) != len(batch) or set(ids) != batch.keys():
                raise ModelContractError("每项失效建议须核实一次")
            for reason in value["gaps"].values():
                if reason.split(" ", 1)[0] not in related:
                    raise ModelContractError("冲突原因应以有效的单个 A 编号及空格开头")

        raw = await generate_validated(
            stage="target_audit",
            inputs=planning_request("retirement", json.dumps(data, ensure_ascii=False)),
            generate=lambda prompt: review(prompt, f"retention-conflicts-{start}"),
            post_validate=validate,
        )
        result = {}
        for k, reason in json.loads(raw)["gaps"].items():
            key, detail = reason.split(" ", 1)
            result[batch[k]["caseId"]] = (related[key]["caseId"], detail)
        return result

    conflicts = {
        k: v
        for b in await review_batches(range(0, len(pending), 6), check_batch)
        for k, v in b.items()
    }
    for item in pending:
        if item["caseId"] in conflicts:
            key, detail = conflicts[item["caseId"]]
            item["retentionReview"].update(hold=True, relatedCaseId=key, reason=detail)
            item["decision"] = "needs_confirmation"


async def finish_history_review(content: dict, review: Review) -> None:
    """Keep distinct library identities. Recommend shared execution only for equivalent checks."""
    findings = content["historicalCaseFindings"]
    await reconcile_retirements(findings, review)
    active = {
        f"C{i}": f
        for i, f in enumerate(findings, 1)
        if f["decision"] in ("modify", "reuse") and f.get("original")
    }
    if len(active) < 2:
        return

    def check(out: dict) -> None:
        seen = set()
        for group in out["groups"]:
            keys = frozenset(group["members"])
            if len(keys) != len(group["members"]) or not keys <= active.keys() or keys in seen:
                raise ModelContractError("每组只能包含不同的有效 C 编号，同组不可重复")
            seen.add(keys)

    data = {key: row.get("draft", row["original"]) for key, row in active.items()}
    raw = await generate_validated(
        stage="shared_observations",
        inputs=planning_request("shared", json.dumps(data, ensure_ascii=False)),
        generate=lambda prompt: review(prompt, "shared-observations"),
        post_validate=check,
    )
    groups = json.loads(raw)["groups"]
    if groups:
        content["sharedChecks"] = [
            {
                "caseIds": [active[key]["caseId"] for key in row["members"]],
                "common": row["common"],
                "keep": row["keep"],
            }
            for row in groups
        ]
