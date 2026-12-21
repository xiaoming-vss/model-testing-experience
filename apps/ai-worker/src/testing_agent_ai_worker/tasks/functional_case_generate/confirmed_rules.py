"""Build one prompt-only decision index from the frozen material and approved scope."""

import json


def with_decisions(material: dict, scope: dict) -> dict:
    """Keep original sources intact. Deduplicate decisions without reclassifying uncertainty."""
    decisions = list(material.get("effectiveDecisions") or [])
    users = {s["id"] for s in material.get("sources", []) if s.get("type") == "user_confirmation"}
    for b in material.get("materialBlocks", []):
        if b.get("sourceId") in users and b.get("content"):
            decisions.append(
                {"source": "user_confirmation", "id": b["id"], "content": b["content"]}
            )
    for field in ("testObjects", "impactAreas", "risks"):
        for row in scope.get(field, []):
            statement = row.get("description") or row.get("impact")
            if not statement or row.get("basisStatus") != "confirmed":
                continue
            if any(
                x in statement
                for x in ("答复", "本轮", "用户确认", "本期范围决定", "明确修订", "取代")
            ):
                decisions.append(
                    {"source": "confirmed_scope", "id": row["id"], "statement": statement}
                )
    if not decisions:
        return material
    unique = {json.dumps(r, ensure_ascii=False, sort_keys=True): r for r in decisions}
    return {**material, "effectiveDecisions": list(unique.values())}
