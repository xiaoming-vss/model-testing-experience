"""Prompt-only projections. Frozen inputs and final validation always keep original identities."""

import json
from collections.abc import Iterable, Iterator
from itertools import combinations


def size(value: object) -> int:
    return len(prompt_json(value))


def prompt_json(value: object) -> str:
    """Use compact JSON for large requests, keeping the contents of strings unchanged."""
    text = json.dumps(value, ensure_ascii=False)
    if len(text) <= 12000:
        return text
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def material_view(material: dict, entries: Iterable[dict]) -> dict:
    """Retain every block body and rule. Only remove unrelated document coordinates."""
    blocks = material.get("materialBlocks", [])
    if not blocks:
        return material
    users = {s["id"] for s in material.get("sources", []) if s.get("type") == "user_confirmation"}
    direct = {b["id"] for b in blocks if b.get("sourceId") in users}
    for entry in entries:
        direct.update(entry.get("materialBlockIds", []))
        direct.update(entry.get("sourceBlockIds", []))
        for criterion in entry.get("criteria", []):
            direct.update(criterion.get("materialBlockIds", []))
    if not direct:
        return material
    parents = {b["id"]: b.get("parentId") for b in blocks}
    queue = list(direct)
    while queue:
        parent = parents.get(queue.pop())
        if parent and parent not in direct:
            direct.add(parent)
            queue.append(parent)
    return {
        **material,
        "materialBlocks": [
            b if b["id"] in direct else {k: v for k, v in b.items() if k != "locator"}
            for b in blocks
        ],
    }


def local_context(material: dict, scope: dict, entries: list[dict]) -> tuple[dict, dict, list[str]]:
    """Project only local inputs. Keep original evidence text and unresolved rules."""
    view = material_view(material, entries)
    blocks = view.get("materialBlocks", [])
    if not blocks or not scope.get("testObjects"):
        return view, scope, []
    fields = {"testObjectIds": "testObjects", "riskIds": "risks", "impactAreaIds": "impactAreas"}
    selected = set()
    direct = set()
    questions = set()

    def collect(row: dict) -> None:
        for field in fields:
            selected.update(row.get(field, []))
        direct.update(row.get("sourceBlockIds", []))
        direct.update(row.get("materialBlockIds", []))
        questions.update(row.get("scopeQuestionIds", []))
        questions.update(row.get("materialQuestionIds", []))

    for entry in entries:
        collect(entry)
        for criterion in entry.get("criteria", []):
            collect(criterion)
    if not direct:
        return view, scope, []
    relevant = [
        q["id"]
        for q in scope.get("openQuestions", [])
        if q["id"] in questions
        or questions.intersection(q.get("sourceQuestionIds", []))
        or direct.intersection(q.get("sourceBlockIds", []))
    ]
    for q in scope.get("openQuestions", []):
        collect(q)
    for q in material.get("questions", []):
        collect(q)
    rows = [r for name in fields.values() for r in scope.get(name, [])]
    known = {r["id"] for r in rows}
    # Never discard an exception, unconfirmed risk or rule without a reliable source.
    for r in rows:
        if r.get("basisStatus") != "confirmed" or not r.get("sourceBlockIds"):
            selected.add(r["id"])
    # Include rules relying on the original batch sources and follow their references.
    for r in rows:
        if direct.intersection(r.get("sourceBlockIds", [])):
            selected.add(r["id"])
    expanded = set()
    while selected - expanded:
        if not selected <= known:
            return view, scope, relevant
        for r in rows:
            if r["id"] in selected - expanded:
                expanded.add(r["id"])
                collect(r)
    projected = dict(scope)
    for name in fields.values():
        if name in scope:
            projected[name] = [r for r in scope[name] if r["id"] in selected]
    return view, projected, relevant


def case_view(case: dict) -> dict:
    """The request-local alias identifies the frozen path, including any adopted draft."""
    return {
        k: v
        for k, v in case.items()
        if k not in {"caseSnapshotId", "requirementId", "suiteId", "contentScope"}
    }


def planning_view(payload: dict, rows: list[dict], *, budget: int = 56000) -> dict:
    """Large current libraries still expose every ID for nomination, never for approval."""
    local = {**payload, "points": rows}
    if size(local) <= budget:
        return local
    preferred = {key for point in rows for key in point.get("preferred", [])}
    full = []
    index = []
    for item in payload["findings"]:
        body = item["case"]
        if item["id"].startswith("L") and item["id"] not in preferred:
            index.append(dict(id=item["id"], module=body.get("module"), title=body["title"]))
        else:
            full.append({**item, "case": case_view(body)})
    return {**local, "findings": full, "libraryIndex": index}


def target_chunks(targets: list[dict]) -> Iterator[list[dict]]:
    """Budget for expected output as well as input, never dividing one target."""
    chunk = []
    conditions = chars = 0
    for target in targets:
        cost = size(target)
        count = len(target.get("criteria", []))
        if chunk and (len(chunk) >= 12 or conditions + count > 48 or chars + cost > 32000):
            yield chunk
            chunk = []
            conditions = chars = 0
        chunk.append(target)
        conditions += count
        chars += cost
    if chunk:
        yield chunk


def global_windows(
    targets: list[dict], costs: dict[str, int], *, budget: int = 200000
) -> list[set[str]]:
    """Cover every relevant cross-module pair without splitting a target's execution paths."""
    modules = {t["id"]: t["module"] for t in targets}
    if len(set(modules.values())) < 2:
        return []
    keys = list(modules)
    if sum(costs[k] for k in keys) <= budget:
        return [set(keys)]

    # Pack half-windows, then compare each pair. Every within-window pair is
    # present in the same comparison too. A very large target stays indivisible.
    groups: list[set[str]] = []
    loads: list[int] = []
    for key in sorted(keys, key=lambda k: -costs[k]):
        for i, load in enumerate(loads):
            if load + costs[key] <= budget // 2:
                groups[i].add(key)
                loads[i] += costs[key]
                break
        else:
            groups.append({key})
            loads.append(costs[key])

    windows = []
    for left, right in combinations(groups, 2):
        window = left | right
        if len({modules[k] for k in window}) > 1:
            windows.append(window)
    return windows


def cross_module_index(
    targets: list[dict], points: list[dict], cases: list[dict]
) -> tuple[dict, dict[str, int]]:
    """Index paths by target. Keep complete evidence text and only one copy of shared references."""
    point_by_id = {p["id"]: p for p in points}
    selected_points = {}
    selected_targets = {}
    weights = {}
    for target in targets:
        key = target["id"]
        row = {k: v for k, v in target.items() if k != "criteria" and v != []}
        if target.get("criteria"):
            row["criteria"] = [
                [g["context"], g["action"], g["expected"]] for g in target["criteria"]
            ]
        selected_targets[key] = row
        weights[key] = size(row)
        for ref in target["pointRefs"]:
            if ref["stage"] != "case_names" or ref["pointId"] not in point_by_id:
                continue
            p = point_by_id[ref["pointId"]]
            brief = {k: p[k] for k in ("id", "materialBlockIds", "confirmedCriteria") if k in p}
            if p["name"] != target["title"]:
                brief["name"] = p["name"]
            selected_points[p["id"]] = brief
            weights[key] += size(brief)

    paths = []
    for case in cases:
        key = case["generationTargetId"]
        path = {
            k: case[k]
            for k in (
                "case_id",
                "generationTargetId",
                "case_title",
                "precondition",
                "test_steps",
                "expected_results",
            )
        }
        if case["sourcePoints"] != selected_targets[key]["pointRefs"]:
            path["sourcePoints"] = case["sourcePoints"]
        paths.append(path)
        weights[key] += size(path)
    return dict(
        targets=list(selected_targets.values()),
        testPoints=list(selected_points.values()),
        cases=paths,
    ), weights
