"""Check whole frozen paths against effective decisions, then prove individual assertions."""

import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from testing_agent_ai_worker.agent.prompt import build_skill_message
from testing_agent_ai_worker.skill_names import CASE_PLANNING_SKILL
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .prompt_scope import case_view
from .review_batches import review_batches
from .validation import OutputValidationError, context, generate_validated

Review = Callable[[str, str], Awaitable[Any]]


def planning_request(mode: str, data: str) -> str:
    return build_skill_message(
        skill_name=CASE_PLANNING_SKILL,
        body_text=f"mode={mode}\n{data}",
        extra_instruction="",
    )


def history_json(**fields) -> str:
    """Keep the decision prefix stable and preserve all business text, including step positions."""
    # The local alias is the only admissible identifier. Never ask the model
    # to copy a platform UUID instead of the alias required by the proof.
    fields["cases"] = {
        alias: {k: v for k, v in case.items() if k != "caseId"}
        for alias, case in fields["cases"].items()
    }
    return json.dumps(fields, ensure_ascii=False, separators=(",", ":"))


async def compatible_library(library: list[dict], rules: list, review: Review) -> list[dict]:
    """Screen the entire snapshot, including steps unrelated to a proposed match."""
    if not rules or not library:
        return library

    async def screen(start: int, items: list[dict], *, split: bool) -> list[dict]:
        rows = {f"L{i}": item for i, item in enumerate(items, start + 1)}
        data = {k: {f: v[f] for f in ("title", "preconditions", "steps")} for k, v in rows.items()}

        def check(out: dict) -> None:
            keys = out["verified"] + list(out["gaps"])
            if len(keys) != len(rows) or set(keys) != rows.keys():
                raise ModelContractError("每个正式编号须且仅须列出一次")

        try:
            raw = await generate_validated(
                stage="target_audit",
                allow_fenced_object=True,
                inputs=planning_request(
                    "library", history_json(effectiveDecisions=rules, cases=data)
                ),
                audit_ids=list(rows),
                max_repairs=1 if split else 0,
                generate=lambda prompt: review(
                    prompt, f"rules-{start}" if split else f"subset-{start}"
                ),
                post_validate=check,
            )
        except OutputValidationError:
            if split and len(items) > 1:
                mid = len(items) // 2
                left = await screen(start, items[:mid], split=False)
                return left + await screen(start + mid, items[mid:], split=False)
            logging.getLogger("testing_agent_ai_worker").warning(
                "library_check_unverified offset=%d count=%d", start, len(items)
            )
            return []
        passed = set(json.loads(raw)["verified"])
        return [item for k, item in rows.items() if k in passed]

    async def batch(start: int) -> list[dict]:
        return await screen(start, library[start : start + 12], split=True)

    batches = await review_batches(range(0, len(library), 12), batch)
    return [row for group in batches for row in group]


async def prove_ordered(
    claims: AsyncIterator[tuple[str, tuple[str, dict]]],
    bodies: dict,
    rules: list,
    review: Review,
    submit: Callable,
    *,
    balance_tail: bool = False,
) -> dict[str, set[int]]:
    """Keep evidence IDs and batch boundaries stable regardless of response timing."""
    failed: dict[str, set[int]] = {}

    def reject(owner: str, position: int) -> None:
        failed.setdefault(owner, set()).add(position)

    checks = {}
    ids = []
    width = 14

    async def batch(start: int) -> set[str]:
        keys = ids[start : start + width]
        targets = {k: dict(case=checks[k][1], assertion=checks[k][2]) for k in keys}
        cases = {
            k: case_view(bodies[k]) for k in dict.fromkeys(t["case"] for t in targets.values())
        }

        def check(out: dict) -> None:
            if (out["proofs"].keys() | out["gaps"].keys()) - targets.keys():
                raise ModelContractError("只能引用本批断言 E 编号")

        try:
            raw = await generate_validated(
                stage="target_dispute",
                allow_fenced_object=True,
                inputs=planning_request(
                    "proof", history_json(effectiveDecisions=rules, targets=targets, cases=cases)
                ),
                generate=lambda prompt: review(prompt, f"claim-{start}"),
                post_validate=check,
                max_repairs=1,
            )
        except OutputValidationError:
            return set(keys)
        out = json.loads(raw)
        # A reported gap vetoes a simultaneous proof for that assertion only.
        misses = (targets.keys() - out["proofs"].keys()) | out["gaps"].keys()
        for k, proofs in out["proofs"].items():
            if k in misses:
                continue
            alias = checks[k][1]
            steps = bodies[alias]["steps"]
            for proof in proofs:
                a, b = proof["trigger"], proof["observation"]
                if not (
                    proof["caseId"] == alias
                    and 1 <= a <= b <= len(steps)
                    and proof["triggerQuote"].strip()
                    and proof["resultQuote"].strip()
                    and proof["triggerQuote"] in steps[a - 1]["action"]
                    and proof["resultQuote"] in steps[b - 1]["expected"]
                ):
                    misses.add(k)
                    break
        return misses

    jobs = []
    async for owner, (alias, point) in claims:
        for position, assertion in enumerate(point.get("assertions", [])):
            detail = [point.get("precondition", ""), point.get("entry", ""), assertion["check"]]
            checks[f"E{len(checks) + 1}"] = (owner, alias, detail, position)
            ids.append(f"E{len(checks)}")
            if not balance_tail and len(ids) % width == 0:
                jobs.append(submit(batch, len(ids) - width))
    if balance_tail:
        # Last few alternatives: no following rank to fill idle slots. Bound the
        # extra context cost by configured capacity and never split a single small job.
        execution = context.get()
        slots = min(execution.review_concurrency if execution else 4, len(ids) // 6)
        if slots > 1 and width < len(ids) <= slots * width:
            width = (len(ids) + slots - 1) // slots
        jobs.extend(submit(batch, i) for i in range(0, len(ids), width))
    elif len(ids) % width:
        jobs.append(submit(batch, len(ids) - len(ids) % width))
    for job in jobs:
        for key in await job:
            reject(checks[key][0], checks[key][3])
    return failed
