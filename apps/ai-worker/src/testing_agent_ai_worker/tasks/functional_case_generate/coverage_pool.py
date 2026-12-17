"""Executable paths from this run and its frozen library."""

from .coverage_inputs import library_findings


def _body(item: dict) -> dict:
    if "case_id" in item:
        return {
            "title": item["case_title"],
            "pre": item["precondition"],
            "steps": list(zip(item["test_steps"], item["expected_results"], strict=True)),
        }
    body = item.get("draft") or item["original"]
    return {
        "title": body["title"],
        "pre": [p["text"] if isinstance(p, dict) else p for p in body["preconditions"]],
        "steps": [(s["action"], s["expected"]) for s in body["steps"]],
    }


def _pool(cases: list[dict], findings: list[dict], library: list[dict]) -> dict[str, dict]:
    pool = {f"N{i}": c for i, c in enumerate(cases, 1)}
    used = {f["caseId"] for f in findings}
    pool.update(
        {
            f"H{i}": c
            for i, c in enumerate(findings, 1)
            if c["decision"] in ("reuse", "modify") and "original" in c
        }
    )
    for f in library_findings(library):
        if f["caseId"] not in used:
            key = f.pop("id")
            old = f.pop("case")
            pool[key] = {**f, "title": old["title"], "pointRefs": []}
    return pool
