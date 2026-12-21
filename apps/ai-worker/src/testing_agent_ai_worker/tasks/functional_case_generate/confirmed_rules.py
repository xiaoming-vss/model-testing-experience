"""Build one prompt-only decision index from the frozen material."""

import json


def with_decisions(material: dict) -> dict:
    """Keep original sources intact. Deduplicate decisions without reclassifying uncertainty."""
    decisions = list(material.get("effectiveDecisions") or [])
    users = {s["id"] for s in material.get("sources", []) if s.get("type") == "user_confirmation"}
    for b in material.get("materialBlocks", []):
        if b.get("sourceId") in users and b.get("content"):
            decisions.append(
                {"source": "user_confirmation", "id": b["id"], "content": b["content"]}
            )
    if not decisions:
        return material
    unique = {json.dumps(r, ensure_ascii=False, sort_keys=True): r for r in decisions}
    return {**material, "effectiveDecisions": list(unique.values())}
