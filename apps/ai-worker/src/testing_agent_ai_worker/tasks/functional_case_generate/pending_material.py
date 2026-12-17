"""Project unconfirmed-only material out of executable checks without editing frozen inputs."""

import json
from copy import deepcopy

from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

PENDING = "待确认，未作为验收依据"


def pending_blocks(material: dict) -> set[str]:
    confirmed = set()
    pending = set()
    for function in material.get("functions", []):
        for section in function.get("sections", []):
            for item in section.get("items", []):
                if item.get("status") == "confirmed":
                    confirmed.update(item.get("materialBlockIds", []))
                elif item.get("status") == "unconfirmed":
                    pending.update(item.get("materialBlockIds", []))
    return pending - confirmed


def generation_material(material: dict) -> dict:
    pending = pending_blocks(material)
    if not pending:
        return material
    result = deepcopy(material)
    for block in result.get("materialBlocks", []):
        if block["id"] in pending:
            block["content"] = {"text": PENDING}
    for function in result["functions"]:
        for section in function.get("sections", []):
            for item in section.get("items", []):
                if item.get("status") == "unconfirmed" and pending.intersection(
                    item.get("materialBlockIds", [])
                ):
                    item["text"] = PENDING
    return result


def project_points(artifact: dict, material: dict) -> dict:
    pending = pending_blocks(material)
    if not pending:
        return artifact
    result = deepcopy(artifact)
    goals = result.get("acceptanceCriteria", [])
    protected = {
        p["id"]
        for p in result["testPoints"]
        if p.get("confirmedCriteria", {}).get("expectedResult")
    }
    affected = set()
    for goal in goals:
        refs = goal["materialBlockIds"]
        if (
            not refs
            or not set(refs) <= pending
            or protected.intersection(goal["pointIds"])
            or goal.get("exclusionReason")
        ):
            continue
        affected.update(goal["pointIds"])
        goal.update(pointIds=[], exclusionReason=PENDING)
    kept = []
    for point in result["testPoints"]:
        refs = point.get("materialBlockIds", [])
        if point["id"] not in protected and pending.intersection(refs):
            remaining = [r for r in refs if r not in pending]
            linked = [g for g in goals if point["id"] in g["pointIds"]]
            if not remaining and not linked:
                continue
            if point["id"] in affected or not remaining:
                checks = [
                    g
                    for g in linked
                    if not pending.intersection(g["materialBlockIds"])
                    and g["pointIds"] == [point["id"]]
                ]
                if not checks:
                    checks = [g for g in linked if not pending.intersection(g["materialBlockIds"])]
                if not checks:
                    raise ModelContractError(
                        "测试点同时引用待确认与已确认要求，请先拆分依据：" + point["id"]
                    )
                point["name"] = (
                    "【"
                    + point["module"]
                    + "】验证"
                    + "；".join(g["action"] + "，" + g["expected"] for g in checks)
                )
                remaining = list(
                    dict.fromkeys(remaining + [r for g in checks for r in g["materialBlockIds"]])
                )
            point["materialBlockIds"] = remaining
        kept.append(point)
    result["testPoints"] = kept
    retained = {p["id"] for p in kept}
    if "reviewIssues" in result:
        result["reviewIssues"] = [
            issue
            for issue in result["reviewIssues"]
            if issue["targetType"] != "testPoint" or issue["targetId"] in retained
        ]
    return result


def confirmed_gaps(gaps: list[dict], material: dict) -> list[dict]:
    """Unconfirmed-only blocks are reported once, outside the missing-path queue."""
    pending = pending_blocks(material)
    return [g for g in gaps if g["blockId"] not in pending]


def attach_pending(content: dict, material: dict, original: dict) -> None:
    pending = pending_blocks(material)
    if not pending:
        return
    by_id = {r["id"]: r for r in original.get("acceptanceCriteria", [])}
    for row in content.get("acceptanceEvidence", []):
        if row.get("exclusionReason") == PENDING and "exclusionReason" not in by_id[row["id"]]:
            frozen = by_id[row["id"]]
            row.clear()
            row.update(frozen, status="pending", evidence=[])
    for block in sorted(pending):
        texts = list(
            dict.fromkeys(
                item["text"]
                for function in material["functions"]
                for section in function["sections"]
                for item in section["items"]
                if item.get("status") == "unconfirmed" and block in item["materialBlockIds"]
            )
        )
        content.setdefault("pendingConfirmations", []).append(dict(blockId=block, items=texts))


def prompt_material(text: str) -> str:
    try:
        material = json.loads(text)
    except ValueError:
        return text
    if not isinstance(material, dict):
        return text
    projected = generation_material(material)
    return text if projected is material else json.dumps(projected, ensure_ascii=False)
