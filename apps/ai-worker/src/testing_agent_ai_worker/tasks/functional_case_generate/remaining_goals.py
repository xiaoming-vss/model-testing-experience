"""A single append-only recovery for unresolved inventory gaps after global review."""

import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .coverage import account_for_goals
from .validation import OutputValidationError, generate_validated, validate_traceable_points


async def complete_missing_goals(
    candidate: dict,
    material: dict,
    scope: dict,
    generate: Callable[[str, str], Awaitable[Any]],
    *,
    rules_path: Path,
) -> dict:
    """Never remove other findings, change accepted points or exempt an unresolved goal."""
    if candidate.get("reviewStatus") != "independent_review_failed":
        return candidate
    pending = {
        g["id"]: g
        for g in candidate.get("acceptanceCriteria", [])
        if not g["pointIds"] and not g.get("exclusionReason")
    }
    if not pending:
        return candidate
    rules = rules_path.read_text(encoding="utf-8")
    # Independent findings about other points must survive a local repair.
    for offset in range(0, len(pending), 6):
        subset = {key: pending[key] for key in list(pending)[offset : offset + 6]}
        try:
            candidate = await _supplement(candidate, material, scope, generate, subset, rules)
        except OutputValidationError:
            # The unresolved conditions stay visible and still block publication.
            continue
    return candidate


async def _supplement(
    candidate: dict,
    material: dict,
    scope: dict,
    generate: Callable[[str, str], Awaitable[Any]],
    pending: dict,
    rules: str,
) -> dict:
    old = candidate["testPoints"]
    missing = account_for_goals(
        {"matches": dict.fromkeys(pending, []), "excluded": {}}, pending, old
    )
    if not all(issue in candidate.get("reviewIssues", []) for issue in missing):
        return candidate
    existing = {p["id"]: p["name"] for p in old}
    evidence = {"material": material, "scope": scope, "missing": pending, "existing": existing}

    def check_draft(out: dict) -> None:
        additions = out["testPoints"]
        if (
            out["reviewStatus"] != "self_review_only"
            or len(additions) > len(pending)
            or out.get("reviewIssues")
            or out.get("acceptanceCriteria")
        ):
            raise ModelContractError("只返回有依据的新增点，不重写清单")
        if any(p["id"] in existing or p["name"] in existing.values() for p in additions):
            raise ModelContractError("新增点与已有点冲突，必须使用新编号和新名称")

    raw = await generate_validated(
        stage="traceable_case_names",
        material=material,
        analysis=scope,
        inputs=rules + "\n\n" + json.dumps(dict(evidence, mode="supplement"), ensure_ascii=False),
        generate=lambda t: generate(t, "supplement"),
        post_validate=check_draft,
    )
    new = json.loads(raw)["testPoints"]

    def check_review(out: dict) -> None:
        account_for_goals(out, pending, old + new)
        if out["excluded"]:
            raise ModelContractError("不得将未覆盖条件改为排除，不能验证时 matches 填空数组")

    review = json.loads(
        await generate_validated(
            stage="coverage_review",
            inputs=rules
            + "\n\n"
            + json.dumps(
                dict(evidence, mode="supplement-review", additions=new), ensure_ascii=False
            ),
            generate=lambda t: generate(t, "supplement-review"),
            post_validate=check_review,
        )
    )
    used = {pid for ids in review["matches"].values() for pid in ids}
    if (
        review["issues"]
        or not all(review["matches"].values())
        or any(p["id"] not in used for p in new)
    ):
        return candidate
    repaired = {
        **candidate,
        "testPoints": old + new,
        "reviewStatus": "independent_reviewed",
        "acceptanceCriteria": [
            {**g, "pointIds": review["matches"][g["id"]]} if g["id"] in pending else g
            for g in candidate["acceptanceCriteria"]
        ],
    }
    outstanding = list(candidate["reviewIssues"])
    for item in missing:
        outstanding.remove(item)
    if outstanding:
        repaired.update(reviewIssues=outstanding, reviewStatus="independent_review_failed")
    else:
        repaired.pop("reviewIssues")
    validate_traceable_points(repaired, material, scope)
    return repaired
