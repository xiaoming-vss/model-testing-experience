"""Bounded draft generation from approved test objects, including shared coverage."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Any
from uuid import uuid4

from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .module_execution import ModuleProgress
from .validation import context, generate_validated, validate_traceable_points


@dataclass(frozen=True)
class PointDraftGroup:
    label: str
    object_ids: tuple[str, ...]


def draft_groups(scope: dict[str, Any]) -> list[PointDraftGroup]:
    """Bound request fan-out without inventing modules or dropping unconfirmed objects."""
    objects = scope.get("testObjects", [])
    if len(objects) < 2:
        return []
    count = min(3, len(objects)) if len(objects) < 6 else 4
    weights = [
        max(
            1,
            len(obj.get("entries", []))
            + len(obj.get("sourceBlockIds", []))
            + sum(obj["id"] in risk.get("testObjectIds", []) for risk in scope.get("risks", [])),
        )
        for obj in objects
    ]

    # Greedy packing needs the fewest contiguous groups at a given weight limit.
    low, high = max(weights), sum(weights)
    while low < high:
        limit = (low + high) // 2
        needed, load = 1, 0
        for weight in weights:
            if load + weight > limit:
                needed += 1
                load = 0
            load += weight
        if needed <= count:
            high = limit
        else:
            low = limit + 1

    groups = []
    start = 0
    for remaining in range(count - 1, -1, -1):
        # Reserve at least one object for each remaining group.
        end, load = start, 0
        while end < len(objects) - remaining and load + weights[end] <= low:
            load += weights[end]
            end += 1
        batch = objects[start:end]
        start = end
        groups.append(
            PointDraftGroup(
                label=f"对象组 {len(groups) + 1}："
                + "、".join(row.get("name", row["id"]) for row in batch),
                object_ids=tuple(row["id"] for row in batch),
            )
        )
    groups.append(PointDraftGroup(label="跨组与公共规则", object_ids=()))
    return groups


def _check_group(value: dict[str, Any], index: int, groups: list[PointDraftGroup]) -> None:
    owners = {object_id: i for i, group in enumerate(groups) for object_id in group.object_ids}
    shared = len(groups) - 1
    if value["reviewStatus"] != "self_review_only" or value.get("reviewIssues"):
        raise ModelContractError("分组初稿须为 self_review_only，不提交独立审查意见")
    for point_index, point in enumerate(value["testPoints"]):
        assigned = {owners[key] for key in point["testObjectIds"]}
        owner = next(iter(assigned)) if len(assigned) == 1 else shared
        if owner != index:
            raise ModelContractError(
                f"分组范围错误：testPoints[{point_index}] 不属于本组，请只返回指定对象或公共范围的测试点"
            )


def merge_drafts(outputs: list[str], material: dict[str, Any], scope: dict[str, Any]) -> str:
    """Deduplicate exact content only; preserve semantic distinctions for global review."""
    result: dict[str, Any] = {
        "schemaVersion": "2.0",
        "artifactType": "traceable_test_points",
        "reviewStatus": "self_review_only",
        "testPoints": [],
    }
    seen = set()
    for output in outputs:
        for point in json.loads(output)["testPoints"]:
            point["materialBlockIds"] = list(
                dict.fromkeys(
                    [
                        *point["materialBlockIds"],
                        *(b for a in point["assertions"] for b in a["materialBlockIds"]),
                    ]
                )
            )
            content = {
                key: sorted(value) if key.endswith("Ids") else value
                for key, value in point.items()
                if key != "id"
            }
            content["assertions"] = [
                {k: v for k, v in a.items() if k != "id"} for a in point["assertions"]
            ]
            signature = json.dumps(content, ensure_ascii=False, sort_keys=True)
            if signature in seen:
                continue
            seen.add(signature)
            point["id"] = f"tp-{len(result['testPoints']) + 1}"
            for n, a in enumerate(point["assertions"], 1):
                a["id"] = f"{point['id']}.a{n}"
            result["testPoints"].append(point)
    validate_traceable_points(result, material, scope)
    return json.dumps(result, ensure_ascii=False)


def group_material(material: dict, scope: dict, group: PointDraftGroup) -> dict:
    assigned = set(group.object_ids)

    def relevant(row: dict) -> bool:
        refs = set(row["testObjectIds"])
        return bool(assigned & refs) if assigned else len(refs) != 1

    impacts = [r for r in scope["impactAreas"] if relevant(r)]
    impact_ids = {r["id"] for r in impacts}
    risks = [
        r for r in scope["risks"] if relevant(r) or impact_ids.intersection(r["impactAreaIds"])
    ]
    if not assigned:
        assigned = {oid for row in impacts + risks for oid in row["testObjectIds"]}
    rows = impacts + risks + [o for o in scope["testObjects"] if o["id"] in assigned]
    ids = {b for row in rows for b in row["sourceBlockIds"]}
    users = {s["id"] for s in material.get("sources", []) if s.get("type") == "user_confirmation"}
    ids.update(b["id"] for b in material["materialBlocks"] if b.get("sourceId") in users)
    functions = []
    for function in material.get("functions", []):
        sections = []
        for section in function.get("sections", []):
            items = [
                item
                for item in section.get("items", [])
                if ids.intersection(item.get("materialBlockIds", []))
            ]
            if items:
                sections.append(dict(section, items=items))
        if sections:
            functions.append(dict(function, sections=sections))
    return {
        **material,
        "functions": functions,
        "materialBlocks": [b for b in material["materialBlocks"] if b["id"] in ids],
        "outline": [
            {k: v for k, v in b.items() if k in ("id", "type", "title", "parentId")}
            for b in material["materialBlocks"]
            if b["id"] not in ids
        ],
    }


async def generate_point_drafts(
    *,
    prompt: str,
    material: dict[str, Any],
    scope: dict[str, Any],
    groups: list[PointDraftGroup],
    progress: ModuleProgress,
    generate: Callable[[str, str], Awaitable[Any]],
) -> str:
    """Generate isolated groups concurrently, then merge before review."""
    slots = asyncio.Semaphore(progress.concurrency)
    dispatch = uuid4().hex
    execution = context.get()
    stopping = False
    plan = [
        {"group": i, "label": group.label, "testObjectIds": list(group.object_ids)}
        for i, group in enumerate(groups)
    ]

    async def run_group(index: int, group: PointDraftGroup) -> str:
        nonlocal stopping
        async with slots:
            if stopping:
                raise asyncio.CancelledError()
            token = None
            try:
                await progress.emit(index, "running")

                async def report(event: dict[str, Any]) -> None:
                    if event.get("status") == "repairing":
                        await progress.emit(
                            index, "repairing", repairAttempt=event["repairAttempt"]
                        )

                if execution:
                    token = context.set(replace(execution, report=report))
                prefix, _, tail = prompt.partition("【需求材料】")
                suffix = ""
                if tail:
                    _, end = json.JSONDecoder().raw_decode(tail.lstrip())
                    suffix = tail.lstrip()[end:]
                group_prompt = (
                    prefix
                    + "【需求材料】"
                    + json.dumps(group_material(material, scope, group), ensure_ascii=False)
                    + (
                        ""
                        if tail
                        else "【需求分析结果 JSON】" + json.dumps(scope, ensure_ascii=False)
                    )
                    + suffix
                    + (
                        "只生成分派对象范围的检查。"
                        if group.object_ids
                        else "只处理跨组流转、公共影响和风险，不重复单对象检查。优先复用对应主功能对象的模块名，不因跨对象流转另建模块。"
                    )
                    + "\n\n【程序分派的测试点初稿分组】\n"
                    + json.dumps(
                        {
                            "group": index,
                            "assignedTestObjectIds": list(group.object_ids),
                            "groups": plan,
                            "sharedGroup": len(groups) - 1,
                        },
                        ensure_ascii=False,
                    )
                )
                output = await generate_validated(
                    stage="traceable_case_names",
                    module=group.label,
                    batch=index + 1,
                    inputs=group_prompt,
                    material=material,
                    analysis=scope,
                    post_validate=lambda value: _check_group(value, index, groups),
                    generate=lambda text: generate(text, f"draft-{dispatch}-{index}"),
                )
                await progress.emit(
                    index, "completed", pointCount=len(json.loads(output)["testPoints"])
                )
                return output
            except asyncio.CancelledError:
                raise
            except Exception:
                stopping = True
                await progress.emit(index, "failed")
                raise
            finally:
                if token is not None:
                    context.reset(token)

    await progress.emit()
    tasks = [asyncio.create_task(run_group(i, group)) for i, group in enumerate(groups)]
    try:
        outputs = await asyncio.gather(*tasks)
        await progress.emit(status="merging")
        return merge_drafts(outputs, material, scope)
    except BaseException:
        stopping = True
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise
