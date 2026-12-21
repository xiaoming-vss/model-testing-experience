"""Independent per-module and cross-module checks of newly planned cases."""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from functools import partial
from pathlib import Path
from typing import Any
from uuid import uuid4

from testing_agent_ai_worker.agent.prompt import build_skill_message
from testing_agent_ai_worker.skill_names import CASE_REVIEW_SKILL
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .case_ids import assign_case_ids
from .case_planning import target_check
from .contracts import DetailedCasesOutput
from .module_execution import ModuleProgress, prepare_module_workspace
from .point_disputes import PointDisputes, ReviewDispute
from .prompt_scope import cross_module_index, global_windows, local_context, prompt_json
from .review_batches import review_batches
from .step_evidence import ensure_step_ids, missing_checks, missing_triggers
from .validation import ClarificationRequired, generate_validated

LOGGER = logging.getLogger("testing_agent_ai_worker")


def _check_issues(output: dict, inputs: dict) -> None:
    material, scope = inputs["material"], inputs["scope"]
    refs = {
        "materialBlockIds": {v["id"] for v in material.get("materialBlocks", [])},
        "materialQuestionIds": {v["id"] for v in material.get("questions", [])},
        "testObjectIds": {v["id"] for v in scope.get("testObjects", [])},
        "impactAreaIds": {v["id"] for v in scope.get("impactAreas", [])},
        "riskIds": {v["id"] for v in scope.get("risks", [])},
        "scopeQuestionIds": {v["id"] for v in scope.get("openQuestions", [])},
        "caseIds": {v["case_id"] for v in inputs["cases"]},
        "testPointIds": {ref["pointId"] for t in inputs["targets"] for ref in t["pointRefs"]},
    }
    for issue in output["issues"]:
        if not (issue["testPointIds"] or issue["caseIds"]):
            raise ModelContractError("用例审查意见必须定位到测试点或用例")
        for key, known in refs.items():
            if len(set(issue[key])) != len(issue[key]) or not set(issue[key]) <= known:
                raise ModelContractError(f"用例审查意见引用无效：{key}")


def _affected(issue: dict, cases: list[dict]) -> set[str]:
    return {
        case["generationTargetId"]
        for case in cases
        if case["case_id"] in issue["caseIds"]
        or any(ref["pointId"] in issue.get("testPointIds", []) for ref in case["sourcePoints"])
    }


def _raw(case: dict) -> dict:
    return {k: v for k, v in case.items() if k not in {"case_id", "sourcePoints"}}


def _in_scope(issue: dict, inputs: dict) -> bool:
    """A local review owns its targets. Global findings require cross-module evidence."""
    affected = _affected(issue, inputs["cases"])
    if inputs["reviewScope"] == "global":
        modules = {t["module"] for t in inputs["targets"] if t["id"] in affected}
        if len(modules) < 2:
            return False
    return True


async def _parallel(
    jobs: list[tuple[int, Callable[[], Awaitable[list[dict]]]]],
) -> list[list[dict]]:
    """Start large reviews first, but apply findings in the original dispatch order."""
    order = sorted(range(len(jobs)), key=lambda index: -jobs[index][0])
    results = await review_batches(order, lambda index: jobs[index][1]())
    ordered: list[list[dict]] = [[] for _ in jobs]
    for index, result in zip(order, results, strict=True):
        ordered[index] = result
    return ordered


class ModuleReviews:
    """Speculate only on validated new batches, never on revisions or global evidence."""

    def __init__(self, submit: Callable, options: dict):
        self.submit = submit
        self.options = options
        self.pending: dict[int, tuple[list[dict], asyncio.Task]] = {}

    def start(self, number: int, rows: list[dict]) -> None:
        async def inspect(_: int) -> list[dict]:
            audit, _ = _review_operations(cases=rows, index=None, **self.options)
            return await audit({c["generationTargetId"] for c in rows}, True)

        self.pending[number] = (rows, self.submit(inspect, number))

    async def complete(self, jobs, cases: list[dict], batches: list[dict]) -> list[list[dict]]:
        """Match by exact ordered snapshot, including case IDs, source refs and steps."""
        tasks = []
        active = [i for i, b in enumerate(batches) if b["targets"]]
        for i, (_, fn) in enumerate(jobs):
            if i < len(active) and active[i] in self.pending:
                original, task = self.pending[active[i]]
                selected = {t["id"] for t in batches[active[i]]["targets"]}
                if original == [c for c in cases if c["generationTargetId"] in selected]:
                    tasks.append(task)
                    continue
                task.cancel()
            tasks.append(self.submit(lambda _, run=fn: run(), i))
        LOGGER.info(
            "functional_review_pipeline session=%s prepared=%d reused=%d",
            self.options["session_key"],
            len(self.pending),
            sum(task in tasks for _, task in self.pending.values()),
        )
        return await asyncio.gather(*tasks)


def _review_operations(
    *,
    cases,
    batches,
    material,
    scope,
    factory,
    config_path,
    directory,
    session_key,
    skill_name,
    media,
    index,
    ownership=None,
):
    targets = [t for b in batches for t in b["targets"]]

    async def call(stage: str, inputs: dict, check: Callable) -> dict:
        key = uuid4()
        started = time.monotonic()
        workspace = prepare_module_workspace(
            directory, key.int, copy_skills=stage == "detailed_cases"
        )
        body = prompt_json(inputs)
        options: dict[str, Any] = {}
        if stage == "detailed_cases":
            prompt = build_skill_message(
                skill_name=skill_name,
                body_text=body,
                extra_instruction="只返回约定的 JSON。",
            )
        else:
            # The complete published review skill is self-contained. No filesystem or shell.
            rules = (
                (directory.parent.parent / "skills" / CASE_REVIEW_SKILL / "SKILL.md").read_text(
                    encoding="utf-8"
                )
                if directory
                else CASE_REVIEW_SKILL
            )
            prompt = f"{rules}\n\n{body}"
            options["tools"] = ()
        async with factory(config_path=config_path, workspace=workspace, **options) as bot:
            raw = await generate_validated(
                stage=stage,
                inputs=prompt,
                post_validate=check,
                generate=lambda text: bot.run(
                    text,
                    session_key=f"{session_key}:{stage}:{key.hex}",
                    **({"media": media} if media else {}),
                ),
            )
        LOGGER.info(
            "case_review_call run_id=%s scope=%s targets=%d cases=%d chars=%d elapsed_ms=%d",
            session_key,
            inputs.get("mode", inputs.get("reviewScope")),
            len(inputs["targets"]),
            len(inputs["cases"]),
            len(body),
            round((time.monotonic() - started) * 1000),
        )
        return json.loads(raw)

    def payload(selected: set[str], findings: list[dict], rows: list[dict]) -> dict:
        selected_targets = [t for t in targets if t["id"] in selected]
        point_ids = {
            ref["pointId"]
            for t in selected_targets
            for ref in t["pointRefs"]
            if ref["stage"] == "case_names"
        }
        data = {
            "material": material,
            "scope": scope,
            "testPoints": [
                p for b in batches for p in b["payload"]["testPoints"] if p["id"] in point_ids
            ],
            "coverageGaps": batches[0]["payload"].get("coverageGaps", []),
            "reviewIssues": [
                i
                for b in batches
                for i in b["payload"].get("reviewIssues", [])
                if i["targetId"] in point_ids or (not i["targetId"] and b is batches[0])
            ],
            "targets": selected_targets,
            "cases": [c for c in rows if c["generationTargetId"] in selected],
            "previousIssues": [i for i in findings if _affected(i, rows) & selected],
        }

        view, data["scope"], _ = local_context(
            material,
            scope,
            [
                *selected_targets,
                *data["testPoints"],
                *data["coverageGaps"],
                *data["previousIssues"],
                *data["reviewIssues"],
            ],
        )
        data["material"] = dict(view)
        return data

    async def audit(selected: set[str], local: bool, prior=None, rows=None) -> list[dict]:
        inputs = payload(selected, prior or [], cases if rows is None else rows)
        if prior is not None:
            inputs["mode"] = "recheck"
        originals = inputs["cases"]
        inputs["reviewScope"] = "module" if local else "global"
        if local:
            owners = {}
            # Only the frozen assignment belongs in this navigation index. Other
            # batches can narrow while this review is in flight or being replayed.
            for target in ownership if ownership is not None else targets:
                if target["id"] not in selected:
                    module = target["module"]
                    owners.setdefault(module, []).append(
                        target["title"].removeprefix(f"【{module}】")
                    )
            inputs["otherModules"] = owners
        if not local:
            # Paths and conditions already include the complete execution semantics.
            # Keep the original blocks, decisions and open questions, omit derived summaries.
            inputs["material"].pop("functions", None)
            visible_points = {v["id"] for v in inputs["testPoints"]}
            inputs.update(
                targets=[t for t in index["targets"] if t["id"] in selected],
                testPoints=[p for p in index["testPoints"] if p["id"] in visible_points],
                cases=[c for c in index["cases"] if c["generationTargetId"] in selected],
            )
        scoped_checks = bool(local and any(t.get("criteria") for t in inputs["targets"]))
        aliases = {f"C{index}": c["case_id"] for index, c in enumerate(originals, 1)}
        if len(originals) > 12 and prior is None:
            inputs["cases"] = [
                {**case, "case_id": alias}
                for case, alias in zip(inputs["cases"], aliases, strict=True)
            ]
        else:
            aliases = {}

        def validate_review(out: dict) -> None:
            _check_issues(out, inputs)
            if scoped_checks:
                missing_checks(inputs, out["verifiedCriteria"])
                missing_triggers(inputs, out["triggerSteps"])

        result = await call(
            "evidence_review" if scoped_checks else "case_review",
            inputs,
            validate_review,
        )
        inputs["cases"] = originals
        for issue in result["issues"]:
            issue["caseIds"] = [aliases.get(k, k) for k in issue["caseIds"]]
        issues = [i for i in result["issues"] if _in_scope(i, inputs)]
        if scoped_checks:
            for item in missing_checks(inputs, result["verifiedCriteria"]) + missing_triggers(
                inputs, result["triggerSteps"]
            ):
                if _in_scope(item, inputs):
                    issues.append(item)
        return issues

    async def correct(batch: dict, selected: set[str], findings: list[dict]) -> list[dict]:
        inputs = payload(selected, findings, cases)
        inputs["mode"] = "repair"
        inputs["module"] = batch["model_name"]
        original = inputs["cases"]
        inputs["relatedCases"] = [
            c
            for c in cases
            if c not in original
            and any(c["case_id"] in i["caseIds"] for i in inputs["previousIssues"])
        ]
        check = target_check(inputs["targets"], batch["model_name"])

        def validate(output: dict) -> None:
            check(output)
            if output.get("removedCases"):
                raise ModelContractError("局部修订须返回目标的完整用例集合")

        try:
            result = await call(
                "detailed_cases",
                inputs,
                validate,
            )
        except ClarificationRequired as exc:
            batch_scope = {"payload": inputs, "targets": inputs["targets"]}
            ids = PointDisputes.locate(batch_scope, str(exc))
            if not ids:
                raise
            issue = {"testPointIds": sorted(ids), "issue": str(exc), "suggestion": ""}
            raise ReviewDispute(str(exc), [issue], original) from exc
        repaired = []
        for target in inputs["targets"]:
            rows = assign_case_ids(
                [c for c in result["cases"] if c["generationTargetId"] == target["id"]],
                [c for c in original if c["generationTargetId"] == target["id"]],
            )
            repaired.extend({**c, "sourcePoints": target["pointRefs"]} for c in rows)
        return repaired

    return audit, correct


async def review_cases(
    *,
    cases: list[dict],
    batches: list[dict],
    material: dict,
    scope: dict,
    factory: Callable[..., Any],
    config_path: str | None,
    directory: Path | None,
    session_key: str,
    skill_name: str,
    progress: ModuleProgress,
    pipeline: ModuleReviews | None = None,
    media: list[str] | None,
    ownership: list[dict] | None = None,
) -> tuple[list[dict], list[dict]]:
    """Review one frozen snapshot and repair affected targets at most once."""
    targets = [t for b in batches for t in b["targets"]]
    await progress.emit(status="merging", reviewRound=1, issueCount=0)
    index, costs = cross_module_index(
        targets, [p for b in batches for p in b["payload"]["testPoints"]], cases
    )
    audit, correct = _review_operations(
        cases=cases,
        batches=batches,
        material=material,
        scope=scope,
        factory=factory,
        config_path=config_path,
        directory=directory,
        session_key=session_key,
        skill_name=skill_name,
        media=media,
        index=index,
        ownership=ownership,
    )
    jobs = []
    for batch in batches:
        selected = {t["id"] for t in batch["targets"]}
        if selected:
            jobs.append((sum(costs[k] for k in selected), partial(audit, selected, True)))
    for window in global_windows(targets, costs):
        jobs.append((sum(costs[k] for k in window), partial(audit, window, False)))
    unique = {}
    results = await pipeline.complete(jobs, cases, batches) if pipeline else await _parallel(jobs)
    for findings in results:
        for issue in findings:
            key = (
                issue["kind"],
                tuple(sorted(set(issue["caseIds"]))),
                tuple(sorted(set(issue["testPointIds"]))),
                issue["issue"].strip(),
            )
            unique.setdefault(key, issue)
    issues = list(unique.values())
    conflicts = [i for i in issues if i["kind"] == "clarification"]
    if conflicts:
        # A genuine conflict cannot be fixed by rewriting or deduplicating cases.
        details = []
        for issue in conflicts:
            refs = issue["testPointIds"] + issue["materialBlockIds"]
            prefix = "、".join(refs) + "：" if refs else ""
            details.append(prefix + issue["issue"])
        raise ReviewDispute("完整用例生成需要补充信息：" + "；".join(details), conflicts, cases)
    if not issues:
        return cases, []
    changed = set().union(*(_affected(i, cases) for i in issues))
    await progress.emit(status="merging", reviewRound=1, issueCount=len(issues))
    repairs = []
    for batch in batches:
        selected = {t["id"] for t in batch["targets"]} & changed
        if selected:
            repairs.append(
                (sum(costs[k] for k in selected), partial(correct, batch, selected, issues))
            )
    replacements = {k: [] for k in changed}
    for group in await _parallel(repairs):
        for case in group:
            replacements[case["generationTargetId"]].append(case)
    updated = []
    for case in cases:
        key = case["generationTargetId"]
        updated.extend(replacements.pop(key, []) if key in changed else [case])
    if cases == updated:
        return cases, issues
    DetailedCasesOutput.model_validate({"cases": [_raw(c) for c in updated]})
    # A structural pass cannot clear a semantic finding. Keep it attached to
    # the final IDs even when a local repair split or replaced the original case.
    live = {c["case_id"] for c in updated}
    for issue in issues:
        affected = _affected(issue, cases)
        surviving = [cid for cid in issue["caseIds"] if cid in live]
        if len(surviving) != len(issue["caseIds"]):
            surviving = [c["case_id"] for c in updated if c["generationTargetId"] in affected]
        issue["caseIds"] = surviving
    # Only a fresh semantic verdict may supersede a local finding on a changed target.
    revised = {
        key
        for key in changed
        if [c for c in cases if c["generationTargetId"] == key]
        != [c for c in updated if c["generationTargetId"] == key]
    }
    retained = list(issues)
    checks = []
    for batch in batches:
        selected = {t["id"] for t in batch["targets"] if t.get("criteria")} & revised
        prior = [i for i in issues if (ids := _affected(i, updated)) and ids <= selected]
        if not prior:
            continue
        retained = [i for i in retained if i not in prior]
        checks.append(
            (sum(costs[k] for k in selected), partial(audit, selected, True, prior, updated))
        )
    if checks:
        await progress.emit(status="merging", reviewRound=2, issueCount=len(issues))
        for findings in await _parallel(checks):
            for issue in findings:
                if issue["kind"] == "clarification":
                    raise ReviewDispute(issue["issue"], [issue], updated)
                if issue not in retained:
                    retained.append(issue)
    return updated, retained


async def recheck_revision(
    *,
    cases: list[dict],
    previous: dict,
    batches: list[dict],
    removed: set[str],
    progress: ModuleProgress,
    **options: Any,
) -> list[dict]:
    """Review changed paths once. Each case is a local target in the revision."""
    original = {c["case_id"]: c for c in previous.get("cases", []) if c.get("case_id")}
    bindings: dict[str, dict[str, int]] = {}
    for row in previous.get("acceptanceEvidence", []):
        for link in row["evidence"]:
            bindings.setdefault(link["caseId"], {})[row["id"]] = link["step"]
    old_issues = []
    for issue in previous.get("reviewIssues", []):
        ids = issue.get("caseIds", [])
        surviving = [key for key in ids if key not in removed]
        if ids and not surviving:
            continue
        old_issues.append({**issue, "caseIds": surviving})
    fields = (
        "case_title",
        "case_module",
        "case_type",
        "priority",
        "precondition",
        "test_steps",
        "expected_results",
    )
    changed = set()
    for case in cases:
        key = case["case_id"]
        old = original.get(key, {})
        if (
            "stepIds" in old
            and "stepIds" not in case
            and old.get("test_steps") == case["test_steps"]
            and old.get("expected_results") == case["expected_results"]
        ):
            case["stepIds"] = old["stepIds"]
        if case.get("criterionSteps"):
            ensure_step_ids(case)
        if (
            any(case.get(k) != old.get(k) for k in fields)
            or bindings.get(key, {}) != case.get("criterionSteps", {})
            or (old.get("stepIds") and old["stepIds"] != case.get("stepIds"))
        ):
            changed.add(key)
    if not changed:
        return old_issues

    rows = [
        dict(c, generationTargetId=c["case_id"], sourcePoints=c.get("sourcePoints", []))
        for c in cases
    ]
    scoped = []
    by_module = {batch["model_name"]: batch for batch in batches}
    for module in dict.fromkeys(c["case_module"] for c in rows):
        batch = by_module.get(module, batches[0])
        targets = [
            dict(
                id=c["case_id"],
                module=c["case_module"],
                title=c["case_title"],
                pointRefs=c["sourcePoints"],
                ruleImpacts=[],
                criteria=[g for g in batch["criteria"] if g["id"] in c.get("criterionSteps", {})],
            )
            for c in rows
            if c["case_module"] == module
        ]
        scoped.append({**batch, "targets": targets})
    audit, _ = _review_operations(cases=rows, batches=scoped, index=None, **options)
    retained = list(old_issues)
    jobs = []
    for batch in scoped:
        selected = {target["id"] for target in batch["targets"]} & changed
        if not selected:
            continue
        selected_points = {
            ref["pointId"]
            for target in batch["targets"]
            if target["id"] in selected
            for ref in target["pointRefs"]
        }
        prior = [
            issue
            for issue in old_issues
            if (ids := _affected(issue, rows))
            and ids <= selected
            and set(issue["caseIds"]) <= selected
            and set(issue.get("testPointIds", [])) <= selected_points
        ]
        retained = [issue for issue in retained if issue not in prior]
        jobs.append((len(selected), partial(audit, selected, True, prior)))
    await progress.emit(status="merging", reviewRound=1, issueCount=len(old_issues))
    for findings in await _parallel(jobs):
        for issue in findings:
            if issue not in retained:
                retained.append(issue)
    return retained
