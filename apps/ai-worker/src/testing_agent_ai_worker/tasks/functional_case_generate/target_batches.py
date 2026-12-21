"""Recover complete planned targets without publishing a partial module."""

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from testing_agent_ai_worker.tasks.output_repair import MAX_REPAIRS
from testing_agent_ai_worker.tasks.runtime_json import strict_json, strip_json_fence

from .batch_recovery import halves, run_partitioned
from .case_planning import target_check
from .validation import (
    CaseRetentionError,
    OutputTruncated,
    OutputValidationError,
    UnassignedTargets,
    context,
    generate_validated,
    validate_output,
)

LOGGER = logging.getLogger("testing_agent_ai_worker")


def scoped_batch(batch: dict, targets: list[dict]) -> dict:
    """Only include the assigned test points and their review issues."""
    ids = {
        ref["pointId"]
        for target in targets
        for ref in target["pointRefs"]
        if ref["stage"] == "case_names"
    }
    payload = batch["payload"]
    assertion_ids = {a["id"] for t in targets for a in t.get("assertions", [])}
    points = []
    for p in payload["testPoints"]:
        if p["id"] in ids:
            points.append(
                {
                    **p,
                    "assertions": [a for a in p.get("assertions", []) if a["id"] in assertion_ids],
                }
            )
    scoped = {**payload, "testPoints": points}
    if "reviewIssues" in payload:
        scoped["reviewIssues"] = [
            i
            for i in payload["reviewIssues"]
            if i["targetType"] == "missing" or i["targetId"] in ids | assertion_ids
        ]
    return {**batch, "payload": scoped, "targets": targets}


def check_new_cases(output: dict, targets: list[dict], module: str) -> None:
    if output.get("removedCases"):
        raise CaseRetentionError("仅当前候选的优化任务允许声明 removedCases")
    target_check(targets, module)(output)


def _bound(rows: list[dict]) -> set[str]:
    return {key for row in rows for key in row.get("assertionSteps", {})}


def _source_requests(target: dict, rows: list[dict], *, narrowed: bool) -> list[dict]:
    """Use the frozen assertion owner. A child may not rebind another child's conditions."""
    bound = _bound(rows)
    refs = {r["pointId"]: r for r in target["pointRefs"] if r["stage"] == "case_names"}
    groups = {}
    for condition in target.get("assertions", []):
        if condition["id"] in bound:
            continue
        owner = condition["pointId"]
        if owner not in refs:
            return []
        groups.setdefault(owner, []).append(condition)
    if not rows and (
        not groups
        or (len(groups) == 1 and not narrowed)
        or groups.keys() != refs.keys()
        or len(refs) != len(target["pointRefs"])
    ):
        # A source with no assertion or an independent historical assertion
        # still needs its own executable path. Never drop it during recovery.
        return []
    return [
        dict(
            target,
            assertions=conditions,
            pointRefs=[refs[owner]],
            sourcePointId=owner,
        )
        for owner, conditions in groups.items()
    ]


def _retained(raw: str, targets: list[dict], module: str) -> dict[str, list[dict]]:
    """A single malformed sibling invalidates all cases of its target."""
    try:
        data = strict_json(strip_json_fence(raw))
    except ValueError:
        return {}
    if (
        not isinstance(data, dict)
        or set(data) - {"cases", "removedCases"}
        or data.get("removedCases") not in (None, [])
        or not isinstance(data.get("cases"), list)
    ):
        return {}
    groups = {t["id"]: [] for t in targets}
    for row in data["cases"]:
        if not isinstance(row, dict) or not isinstance(key := row.get("generationTargetId"), str):
            if len(targets) > 1:
                raise UnassignedTargets(f"模块 {module} 的用例缺少目标编号")
            return {}
        if key in groups:
            groups[key].append(row)
    kept = {}
    for target in targets:
        key = target["id"]
        if not groups[key]:
            continue
        try:
            value = json.loads(
                validate_output("detailed_cases", json.dumps({"cases": groups[key]}))
            )
            bound = _bound(value["cases"])
            conditions = target.get("assertions", [])
            if conditions and not bound:
                continue
            subset = dict(target, assertions=[g for g in conditions if g["id"] in bound])
            check_new_cases(value, [subset], module)
        except (ValueError, TypeError):
            continue
        kept[key] = value["cases"]
    if not kept and len(targets) > 1 and data["cases"]:
        raise UnassignedTargets(f"模块 {module} 无法定位有效目标，请缩小生成范围")
    return kept


async def generate_targets(
    batch: dict,
    number: int,
    prompt: Callable[[dict], str],
    generate: Callable[[str, str], Awaitable[Any]],
) -> str:
    """Retry missing groups once in a fresh session, keeping complete siblings."""
    module = batch["model_name"]
    execution = context.get()
    journal = execution.checkpoint if execution else None

    async def supplement(
        requests: list[dict], path: str, previous: list[dict], kept: dict[str, list[dict]]
    ) -> None:
        for index, target in enumerate(requests):
            # This is the last bounded fallback, within the original call budget.
            part = scoped_batch(batch, [target])
            part["retainedTitles"] = [c["case_title"] for c in previous]
            suffix = f"{path}-source-{index}"
            raw = await generate_validated(
                stage="detailed_cases",
                module=module,
                batch=number,
                inputs=prompt(part),
                previous_cases=previous,
                generate=lambda text: generate(text, suffix),
                post_validate=lambda data: check_new_cases(data, [target], module),
                allow_fenced_object=True,
                format_repair_only=True,
                max_repairs=1,
            )
            added = json.loads(raw)["cases"]
            kept.setdefault(target["id"], []).extend(added)
            previous.extend(added)

    async def write(targets: list[dict], path: str, *, siblings: list[dict] | None = None) -> str:
        patch = siblings is not None
        inputs = prompt(scoped_batch(batch, targets)) if path else original
        partial_key = (
            journal.reserve(["retained-v2", number, path, inputs, siblings]) if journal else None
        )
        saved = None
        if journal and partial_key and partial_key in journal.previous:
            saved = await asyncio.to_thread(journal.read, partial_key)

        async def recover(raw: str) -> str | None:
            try:
                kept = _retained(raw, targets, module)
            except UnassignedTargets:
                if not patch:
                    raise
                kept = {}
            return await complete(kept)

        async def complete(kept: dict[str, list[dict]]) -> str | None:
            missing = []
            requests = []
            for target in targets:
                rows = kept.get(target["id"], [])
                if not rows and not patch and len(targets) > 1:
                    missing.append(target)
                    continue
                parts = _source_requests(target, rows, narrowed=bool(kept))
                if not rows and not parts:
                    return None
                requests.extend(parts)
            if not kept and not requests:
                return None
            retained = [c for group in kept.values() for c in group]
            try:
                subset = validate_output(
                    "detailed_cases", json.dumps({"cases": retained}), previous_cases=siblings or ()
                )
            except (ValueError, TypeError):
                return None
            if missing or requests:
                LOGGER.info(
                    "functional_target_patch task_id=%s run_id=%s batch=%d kept=%d missing=%d sources=%d",
                    execution.task_id if execution else "",
                    execution.run_id if execution else "",
                    number,
                    len(kept),
                    len(missing),
                    len(requests),
                )
                if journal and partial_key and not saved and retained:
                    await asyncio.to_thread(journal.write, partial_key, subset)
            if missing:
                corrected = await write(missing, path + "patch", siblings=retained)
                for row in json.loads(corrected)["cases"]:
                    kept.setdefault(row["generationTargetId"], []).append(row)
                    retained.append(row)
            if requests:
                try:
                    await supplement(requests, path, [*(siblings or []), *retained], kept)
                except OutputTruncated as exc:
                    raise OutputValidationError(str(exc)) from exc
            return json.dumps({"cases": [c for t in targets for c in kept[t["id"]]]})

        try:
            return await generate_validated(
                stage="detailed_cases",
                module=module,
                batch=number,
                inputs=inputs,
                initial_response=saved,
                previous_cases=siblings or (),
                generate=lambda text: generate(text, path),
                post_validate=lambda data: check_new_cases(data, targets, module),
                recover_invalid=recover,
                allow_fenced_object=True,
                format_repair_only=patch,
                max_repairs=1 if patch else MAX_REPAIRS,
            )
        except OutputTruncated as exc:
            if not patch and len(targets) > 1:
                raise
            # A lone merged target cannot be bisected at the batch boundary.
            # Only its original sources are eligible for a final fallback.
            recovered = await complete({})
            if recovered is None:
                raise OutputValidationError(str(exc)) from exc
            try:
                result = validate_output("detailed_cases", recovered, previous_cases=siblings or ())
                check_new_cases(json.loads(result), targets, module)
            except (TypeError, ValueError) as error:
                raise OutputValidationError(f"模块 {module} 按来源补写后校验失败") from error
            return result

    original = prompt(batch)
    parts = await run_partitioned(
        batch["targets"],
        stage="detailed_cases",
        identity=[number, original],
        run=write,
        divide=halves,
    )
    if len(parts) == 1:
        return parts[0]
    merged = {"cases": [c for part in parts for c in json.loads(part)["cases"]]}
    try:
        result = validate_output("detailed_cases", json.dumps(merged))
        check_new_cases(merged, batch["targets"], module)
    except (ValueError, TypeError) as exc:
        raise OutputValidationError(f"模块 {module} 拆批合并后用例或目标校验失败") from exc
    return result
