"""Build fixed per-point requirements and stage-specific checks from frozen sources."""

import re
from collections import defaultdict


def stage_scope(target: dict, material: dict, facts: list[str]) -> tuple[str, ...]:
    """Only expand explicit universal requirements with a unique, locally enumerated stage list."""
    name = target["name"].split("】")[-1]
    if not re.search(r"(?:当前|各个?|每个|任一|所有)阶段", name):
        return ()
    if not any(re.search(r"(?:任一|每个|各个?|所有)阶段", text) for text in facts):
        return ()
    scopes = set()
    for block in material.get("materialBlocks", []):
        if block["id"] not in target.get("materialBlockIds", []):
            continue
        content = block.get("content")
        if not isinstance(content, dict) or not isinstance(content.get("items"), list):
            continue
        items = content["items"]
        stages = tuple(
            dict.fromkeys(
                m[1]
                for text in items
                if isinstance(text, str)
                if (m := re.match(r"^([\w-]{1,24}?)阶段(?:成功|失败)?\s*[：:=]", text.strip()))
                and m[1] not in {"本", "当前", "下一", "任一", "所有", "各"}
            )
        )
        if len(stages) > 1:
            scopes.add(stages)
    if len(scopes) != 1:
        return ()
    stages = next(iter(scopes))
    if any(stage in name for stage in stages):
        return ()
    return stages


def scoped_checks(targets: dict, material: dict, criteria: list[dict]) -> tuple[dict, dict]:
    facts = [
        item
        for f in material.get("functions", [])
        for section in f.get("sections", [])
        for item in section.get("items", [])
        if item.get("status") == "confirmed"
    ]
    limits = defaultdict(list)
    for row in criteria:
        if (
            len(row.get("pointIds", [])) != 1
            or row.get("exclusionReason")
            or row.get("status") in ("pending", "excluded")
        ):
            continue
        if all(k in row for k in ("context", "action", "expected")):
            limits[row["pointIds"][0]].append([row[k] for k in ("context", "action", "expected")])
    checks = {}
    stages = {}
    for key, point in targets.items():
        refs = set(point.get("materialBlockIds", []))
        confirmed = list(
            dict.fromkeys(
                item["text"]
                for item in facts
                if refs.intersection(item.get("materialBlockIds", []))
            )
        )
        branches = stage_scope(point, material, confirmed)
        stages[key] = branches
        for index, stage in enumerate(branches or ("",), 1):
            label = key
            if stage:
                label = f"{key}#{index}"
                while label in targets or label in checks:
                    label += "#"
            checks[label] = dict(
                point=key,
                stage=stage,
                target=point["name"],
                confirmed=confirmed,
                criteria=limits[key],
            )
    return checks, stages
