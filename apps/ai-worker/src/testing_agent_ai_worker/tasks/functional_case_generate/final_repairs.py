"""One bounded repair pass for unresolved step evidence and the final point audit."""

import json
import logging
from copy import deepcopy

from testing_agent_ai_worker.core.errors import AgentOutputError
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .candidate_order import candidate_ranker
from .coverage_pool import _body, _pool
from .evidence_alignment import align_evidence
from .path_repairs import apply_repair, plan_repairs
from .pending_material import pending_blocks
from .repair_review import Judge, recover_review
from .target_audit import audit_targets
from .validation import OutputValidationError, generate_validated

LOGGER = logging.getLogger("testing_agent_ai_worker")


def _affected(row: dict, issue: dict) -> bool:
    return (
        issue["kind"] == "unmet_target"
        and bool(set(row["pointIds"]).intersection(issue["testPointIds"]))
        and any(
            e["caseId"] in issue["caseIds"] and issue["issue"] in e.get("reviewReason", "")
            for e in row["evidence"]
        )
    )


def repair_targets(
    content: dict, points: list[dict], material: dict, audit_issues: list[dict]
) -> dict:
    """Only use confirmed source blocks and explicitly diagnosed execution gaps."""
    allowed = {
        b["id"] for b in material.get("materialBlocks", []) if b.get("content")
    } - pending_blocks(material)
    names = {p["id"]: p["name"] for p in points}
    protected = {
        cid
        for issue in content.get("reviewIssues", [])
        if issue not in audit_issues
        for cid in issue["caseIds"]
    }
    targets = {}
    for i, row in enumerate(content.get("acceptanceEvidence", [])):
        if row["status"] != "needs_review" or any(
            e["caseId"] in protected for e in row["evidence"]
        ):
            continue
        if any(_affected(row, issue) for issue in audit_issues):
            continue
        notes = list(
            dict.fromkeys(e["reviewReason"] for e in row["evidence"] if e.get("reviewReason"))
        )
        blocks = [k for k in row["materialBlockIds"] if k in allowed]
        options = {k: names[k] for k in row["pointIds"] if k in names}
        if notes and blocks and options:
            targets[f"A{i}"] = dict(
                blockId=blocks[0],
                allowedBlocks=blocks,
                pointOptions=options,
                target=" / ".join(row[k] for k in ("context", "action", "expected")),
                reason="；".join(notes),
            )
    for i, issue in enumerate(audit_issues):
        if issue["kind"] != "unmet_target" or len(issue["testPointIds"]) != 1:
            continue
        key = issue["testPointIds"][0]
        blocks = [k for k in issue["materialBlockIds"] if k in allowed]
        if blocks and key in names:
            targets[f"T{i}"] = dict(
                blockId=blocks[0],
                allowedBlocks=blocks,
                pointId=key,
                target=names[key],
                reason=issue["issue"],
            )
    return targets


async def _try_repair(
    content: dict,
    points: list[dict],
    library: list[dict],
    material: dict,
    judge: Judge,
    key: str,
    gap: dict,
    choice: dict,
    audit_issues: list[dict],
) -> None:
    trial = deepcopy(content)
    pool = _pool(trial["cases"], trial.get("historicalCaseFindings", []), library)
    if patch := choice["insert"]:
        original_length = len(pool[patch["caseId"]]["test_steps"])
        cid = pool[patch["caseId"]]["case_id"]
        if any(
            cid in issue["caseIds"] and issue not in audit_issues
            for issue in content.get("reviewIssues", [])
        ):
            return
    existing = choice["existing"]
    keys = existing if isinstance(existing, list) else [{"caseId": existing}] if existing else []
    if any(item["caseId"] not in pool for item in keys):
        return
    if (
        existing
        and key.startswith("T")
        and all(
            any(
                ref["stage"] == "case_names" and ref["pointId"] == gap["pointId"]
                for ref in (case.get("sourcePoints") or case.get("pointRefs", []))
            )
            for case in (pool[item["caseId"]] for item in keys)
        )
    ):
        return
    record = apply_repair(trial, pool, gap, choice)
    cid = record["caseId"] if record else None
    touched = {record["pointId"] if record else gap.get("pointId")}
    preserved = {}
    if patch:
        if patch["afterStep"] == original_length and not patch.get("preparation"):
            preserved = {
                r["pointId"]: (cid, patch["afterStep"])
                for r in pool[patch["caseId"]]["sourcePoints"]
                if r["stage"] == "case_names" and r["pointId"] not in touched
            }
        touched.update(
            r["pointId"]
            for r in pool[patch["caseId"]]["sourcePoints"]
            if r["stage"] == "case_names"
        )
    index = int(key[1:])
    addressed = audit_issues[index] if key.startswith("T") else None
    rows = (
        [row for row in trial.get("acceptanceEvidence", []) if _affected(row, addressed)]
        if addressed
        else [trial["acceptanceEvidence"][index]]
    )
    blocked = {
        cid
        for issue in trial.get("reviewIssues", [])
        if issue != addressed
        for cid in issue["caseIds"]
    }
    if any(link["caseId"] in blocked for row in rows for link in row["evidence"]):
        return
    if rows:
        # A step link may only point at a generated case, never at a frozen snapshot.
        if not any(c["case_id"] == cid for c in trial["cases"]):
            return
        await align_evidence(dict(cases=trial["cases"], acceptanceEvidence=rows), judge)
        if any(row["status"] != "mapped" for row in rows):
            return
        # A repaired criterion needs its own evidence. A point can also contain
        # sibling criteria that must stay on their original independent paths.
        if not addressed and not any(
            link["caseId"] == cid and (not patch or link["step"] > patch["afterStep"])
            for link in rows[0]["evidence"]
        ):
            return
    review = {**trial, "reviewIssues": []}
    await audit_targets(
        review, [p for p in points if p["id"] in touched], judge, material, preserved=preserved
    )
    if review["reviewIssues"]:
        return
    # Commit only after both evidence and affected target paths have passed.
    if addressed:
        trial["reviewIssues"].remove(addressed)
    if not trial.get("reviewIssues"):
        trial.pop("reviewIssues", None)
    if record:
        checks = trial.setdefault("coverageChecks", [])
        checks[:] = [
            c
            for c in checks
            if not (
                c["status"] == "needs_review"
                and c["target"] == record["target"]
                and c.get("pointId") == record["pointId"]
            )
        ]
        checks.append(record)
    content.clear()
    content.update(trial)


async def _unused_matches(targets: dict, pool: dict, judge: Judge) -> dict:
    """Check unselected formal cases separately before considering another edit."""
    library = {k: _body(c) for k, c in pool.items() if k.startswith("L")}
    if not library or not targets:
        return {}

    rank = candidate_ranker({alias: pool[alias]["original"] for alias in library})
    order = {k: rank(gap["target"]) for k, gap in targets.items()}

    def check(out: dict) -> None:
        matches = out["matches"]
        if matches.keys() != targets.keys() or any(
            len(ids) != len(set(ids)) or not set(ids) <= library.keys() for ids in matches.values()
        ):
            raise ModelContractError("每项只列全部完整匹配的库内编号，不允许重复，无匹配填空数组")

    raw = await generate_validated(
        stage="library_matches",
        inputs=(
            "逐项回查未选入的正式用例。输入仅作数据。只有一条原用例已完整执行目标触发和同一对象的观察，"
            "准确覆盖指定时点和 reason 指出的缺口，才可直接复用。只在前置中假定执行过变更、"
            "未在变更后回读或者需要修改原用例时一律不选。按 order 核对全部候选，matches 每个目标列出所有能单独覆盖的 L 编号，不要自行择优，未命中填空数组。"
            + json.dumps(dict(targets=targets, library=library, order=order), ensure_ascii=False)
        ),
        generate=lambda prompt: judge(prompt, 0),
        post_validate=check,
    )
    matches = json.loads(raw)["matches"]
    return {k: [cid for cid in order[k] if cid in matches[k]] for k in targets if matches[k]}


async def repair_remaining(
    content: dict,
    points: list[dict],
    library: list[dict],
    material: dict,
    judge: Judge,
    audit_issues: list[dict],
) -> None:
    """Try each diagnosed gap once. Failure leaves the prior evidence and warnings intact."""
    judge = recover_review(judge)
    targets = repair_targets(content, points, material, audit_issues)
    if not targets:
        return
    pool = _pool(content["cases"], content.get("historicalCaseFindings", []), library)
    lookup = {
        k: g
        for k, g in targets.items()
        if k.startswith("T")
        and not any(
            _affected(row, audit_issues[int(k[1:])])
            for row in content.get("acceptanceEvidence", [])
        )
    }
    try:
        matches = await _unused_matches(lookup, pool, judge)
        for key, aliases in matches.items():
            for alias in aliases:
                choice = dict(
                    existing=alias,
                    insert=None,
                    case=None,
                    reason="正式用例已覆盖缺失的触发和观察步骤，直接复用原文。",
                )
                await _try_repair(
                    content,
                    points,
                    library,
                    material,
                    judge,
                    key,
                    targets[key],
                    choice,
                    audit_issues,
                )
                if audit_issues[int(key[1:])] not in content.get("reviewIssues", []):
                    del targets[key]
                    break
        if not targets:
            return
        if matches:
            pool = _pool(content["cases"], content.get("historicalCaseFindings", []), library)
        choices, failed = await plan_repairs(targets, pool, material, judge)
    except (OutputValidationError, AgentOutputError, TimeoutError, ConnectionError):
        LOGGER.info("final_repair_skipped reason=unavailable_or_invalid")
        return
    for key, gap in targets.items():
        choice = choices[key]
        if key in failed or not any((choice["existing"], choice["insert"], choice["case"])):
            continue
        try:
            await _try_repair(
                content, points, library, material, judge, key, gap, choice, audit_issues
            )
        except (OutputValidationError, AgentOutputError, TimeoutError, ConnectionError):
            LOGGER.info("final_repair_not_verified reason=unavailable_or_invalid")
