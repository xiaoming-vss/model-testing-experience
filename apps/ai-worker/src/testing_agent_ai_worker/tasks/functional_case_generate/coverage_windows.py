"""Keep whole execution paths together and compare likely duplicates across modules."""

import json
from itertools import combinations
from math import sqrt

from .candidate_order import _pairs


def size(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def _score(left: set[str], right: set[str]) -> float:
    return len(left & right) / sqrt(max(1, len(left) * len(right)))


def duplicate_candidates(bodies: dict[str, dict]) -> list[tuple[str, str]]:
    """Rank only. Every proposed transfer still needs independent step-by-step approval."""
    terms = {k: _pairs(str(c["steps"])) for k, c in bodies.items()}
    titles = {k: _pairs(c["title"].split("】")[-1]) for k, c in bodies.items()}
    ranked = {}
    for a, b in combinations(bodies, 2):
        if not a.startswith("N"):
            continue
        closeness = _score(terms[a], terms[b])
        if closeness < 0.46:
            continue
        score = 0.8 * closeness + 0.2 * _score(titles[a], titles[b])
        if score < 0.54 and closeness < 0.76:
            continue
        if b.startswith("N") and len(bodies[a]["steps"]) >= len(bodies[b]["steps"]):
            a, b = b, a
        ranked.setdefault(a, []).append((score, b))
    return [(k, b) for k, items in ranked.items() for _, b in sorted(items, reverse=True)[:3]]


def scan_windows(payload: dict, points: list[dict], pool: dict, budget: int = 56000) -> list[dict]:
    """Split by material provenance before adding nearby complete paths within budget."""
    blocks = payload["blocks"]
    cases = payload["cases"]
    if len(blocks) <= 32 and size(payload) <= budget:
        return [payload]
    indexed = {p["id"]: set(p.get("materialBlockIds", [])) for p in points}
    refs = {
        k: {
            r["pointId"]
            for r in v.get("sourcePoints", v.get("pointRefs", []))
            if r["stage"] == "case_names"
        }
        for k, v in pool.items()
    }
    terms = {k: _pairs(str(v)) for k, v in cases.items()}
    costs = {k: size({k: v}) for k, v in cases.items()}
    windows = []

    def split(ids: list[str]) -> None:
        selected = {k: blocks[k] for k in ids}
        names = {k: v for k, v in payload["points"].items() if indexed[k].intersection(ids)}
        related = [k for k in cases if refs[k].intersection(names)]
        base = dict(payload, blocks=selected, points=names, cases={})
        fixed = size(base)
        if len(ids) > 1 and (
            len(ids) > 24 or fixed + sum(costs[k] for k in related) > budget * 0.9
        ):
            half = len(ids) // 2
            split(ids[:half])
            split(ids[half:])
            return
        query = _pairs(str(selected) + str(names))
        order = sorted(cases, key=lambda k: (k not in related, -_score(query, terms[k])))
        remaining = budget - fixed
        for key in order:
            if costs[key] <= remaining:
                base["cases"][key] = cases[key]
                remaining -= costs[key]
        # A single block can own more paths than fit in the budget. Show all
        # directly linked paths, including an indivisible large case, on extra pages.
        windows.append(base)
        extra = {}
        for key in related:
            if key in base["cases"]:
                continue
            if extra and fixed + size(extra) + costs[key] > budget:
                windows.append(dict(base, cases=extra))
                extra = {}
            extra[key] = cases[key]
        if extra:
            if not base["cases"]:
                windows.pop()
            windows.append(dict(base, cases=extra))

    split(list(blocks))
    return windows


def related_paths(anchors: dict, candidates: dict, budget: int) -> dict:
    """Give every source candidate its closest alternatives before filling spare space."""
    if size(candidates) <= budget:
        return candidates
    terms = {k: _pairs(str(v)) for k, v in candidates.items()}
    choices = []
    for row in anchors.values():
        query = _pairs(str(row))
        choices.append(sorted(terms, key=lambda k: -_score(query, terms[k])))
    result = {}
    for layer in zip(*choices):
        for k in layer:
            if k not in result and size({k: candidates[k]}) <= budget:
                result[k] = candidates[k]
                budget -= size({k: candidates[k]})
    return result
