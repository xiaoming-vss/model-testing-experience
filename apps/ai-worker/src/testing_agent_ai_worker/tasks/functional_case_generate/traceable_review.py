"""Generate and independently review traceable points against frozen inputs."""

import asyncio
import json
import logging
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from testing_agent_ai_worker.agent.prompt import build_skill_message
from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

from .coverage import account_for_goals, criterion_rows, preserve_unaffected, risk_findings
from .module_execution import ModuleProgress
from .point_drafts import PointDraftGroup, draft_groups, generate_point_drafts
from .point_revision import PointRevision, build_point_revision
from .remaining_goals import complete_missing_goals
from .review_scope import revision_scope
from .validation import (
    OutputValidationError,
    context,
    generate_validated,
    validate_traceable_points,
)

MAX_CORRECTIONS = 2
BATCH_SIZE = 10
LOGGER = logging.getLogger("testing_agent_ai_worker")


def _validate_review(
    review: dict[str, Any],
    phase: str,
    points: list[dict],
    material: dict,
    scope: dict,
) -> None:
    allowed = {
        "basis": {"testPoint"},
        "coverage": {"testPoint", "missing"},
    }[phase]
    point_ids = {point["id"] for point in points}
    refs = {
        "materialBlockIds": {row["id"] for row in material["materialBlocks"]},
        "materialQuestionIds": {row["id"] for row in material["questions"]},
        "testObjectIds": {row["id"] for row in scope["testObjects"]},
        "impactAreaIds": {row["id"] for row in scope["impactAreas"]},
        "riskIds": {row["id"] for row in scope["risks"]},
        "scopeQuestionIds": {row["id"] for row in scope["openQuestions"]},
    }
    for issue in review["issues"]:
        target_type, target = issue["targetType"], issue["targetId"]
        if target_type not in allowed:
            raise OutputValidationError("独立审查的问题类型与审查阶段不符")
        if target_type == "missing":
            if target is not None or issue["kind"] != "missing":
                raise OutputValidationError("独立审查的遗漏目标无效")
            if not issue["materialBlockIds"]:
                raise OutputValidationError("独立审查的遗漏测试点缺少材料依据")
        elif target not in point_ids or issue["kind"] == "missing":
            raise OutputValidationError("独立审查引用了不存在的目标")
        if not any(issue[key] for key in refs):
            raise OutputValidationError("独立审查缺少材料或范围分析引用")
        for key, valid in refs.items():
            if len(issue[key]) != len(set(issue[key])) or not set(issue[key]) <= valid:
                raise OutputValidationError(f"独立审查包含无效引用：{key}")


def _finding_key(issue: dict) -> tuple:
    """Compare affected targets and typed evidence independently of wording."""
    return (
        issue["kind"],
        issue["targetType"],
        issue["targetId"],
        tuple((key, tuple(sorted(issue[key]))) for key in sorted(issue) if key.endswith("Ids")),
        issue["issue"] if issue["targetType"] == "missing" else "",
    )


async def generate_traceable_points(
    *,
    generation_input: str,
    material: dict,
    scope: dict,
    workspace: str,
    generate: Callable[[str, str], Awaitable[Any]],
    skill_name: str,
    autonomous_review: bool = False,
    parallel_draft: bool = False,
    point_rules: tuple[str, str] | None = None,
    goals: dict[str, dict] | None = None,
    previous_exclusions: list[dict] | None = None,
    point_revision: PointRevision | None = None,
) -> str:
    """Generate bounded groups and retain global review before publishing a candidate."""
    groups = draft_groups(scope) if parallel_draft and point_revision is None else []
    progress = (
        ModuleProgress([group.label for group in groups], context.get(), stage="case_names")
        if groups
        else None
    )
    try:
        result = await _generate_reviewed_points(
            generation_input=generation_input,
            point_rules=point_rules,
            material=material,
            scope=scope,
            workspace=workspace,
            generate=generate,
            skill_name=skill_name,
            autonomous_review=autonomous_review,
            point_revision=point_revision,
            groups=groups,
            goals=goals or {},
            previous_exclusions=previous_exclusions or [],
            progress=progress,
        )
        if goals and point_revision is None:
            artifact = json.loads(result)
            repaired = await complete_missing_goals(
                artifact,
                material,
                scope,
                generate,
                rules_path=Path(workspace)
                / "skills"
                / skill_name
                / "references"
                / "coverage-supplement.md",
            )
            if repaired is not artifact:
                result = json.dumps(repaired, ensure_ascii=False)
        if progress:
            artifact = json.loads(result)
            await progress.emit(
                status="completed"
                if artifact["reviewStatus"] == "independent_reviewed"
                else "review_failed",
                issueCount=len(artifact.get("reviewIssues", [])),
            )
        return result
    except BaseException as error:
        if progress:
            await progress.stop(
                "canceled" if isinstance(error, asyncio.CancelledError) else "failed"
            )
        raise


async def _generate_reviewed_points(
    *,
    generation_input: str,
    material: dict,
    scope: dict,
    workspace: str,
    generate: Callable[[str, str], Awaitable[Any]],
    skill_name: str,
    autonomous_review: bool = False,
    point_revision: PointRevision | None,
    goals: dict[str, dict],
    previous_exclusions: list[dict],
    point_rules: tuple[str, str] | None,
    groups: list[PointDraftGroup],
    progress: ModuleProgress | None,
) -> str:
    """Review the draft fully, then review only revisions and their affected scope."""
    ref_dir = Path(workspace) / "skills" / skill_name / "references"
    audit_rules = (ref_dir / "design-audit.md").read_text(encoding="utf-8")
    review_rules = (ref_dir / "independent-review.md").read_text(encoding="utf-8")
    delegation_rules = (
        (ref_dir / "subagent.md").read_text(encoding="utf-8") if autonomous_review else ""
    )
    evidence = json.dumps(
        {
            "material": material,
            "scope": scope,
            **({"pointRevision": point_revision} if point_revision else {}),
        },
        ensure_ascii=False,
    )
    history: list[dict] = []
    previous: dict[str, Any] | None = None
    issues: list[dict[str, Any]] = []
    execution = context.get()

    async def timed_generate(text: str, phase: str) -> Any:
        started = time.monotonic()
        status = "failed"
        usage: dict = {}
        try:
            result = await generate(text, phase)
            usage = getattr(result, "usage", {}) or {}
            status = "completed"
            return result
        finally:
            LOGGER.info(
                "traceable_review_call task_id=%s run_id=%s phase=%s status=%s elapsed_ms=%d input_chars=%d subagents=%s subagent_input=%s subagent_output=%s",
                execution.task_id if execution else "",
                execution.run_id if execution else "",
                phase,
                status,
                round((time.monotonic() - started) * 1000),
                len(text),
                usage.get("subagent_count", 0),
                usage.get("subagent_input", 0),
                usage.get("subagent_output", 0),
            )

    mapping: dict = {}

    def finish(candidate: dict) -> str:
        if goals and mapping:
            candidate["acceptanceCriteria"] = criterion_rows(goals, mapping)
        if previous_exclusions:
            candidate.setdefault("acceptanceCriteria", []).extend(previous_exclusions)
        for risk, ids in mapping.get("riskMatches", {}).items():
            for point in candidate["testPoints"]:
                if point["id"] in ids and risk not in point["riskIds"]:
                    point["riskIds"].append(risk)
        validate_traceable_points(candidate, material, scope)
        return json.dumps(candidate, ensure_ascii=False)

    if goals:
        generation_input += "\n【独立推导的覆盖清单】\n" + json.dumps(goals, ensure_ascii=False)
    draft_input = correction_input = generation_input
    if point_rules:
        core, group_rules = point_rules
        loader = build_skill_message(skill_name=skill_name, body_text="", extra_instruction="")
        correction_input = core + generation_input.removeprefix(loader)
        draft_input = correction_input + "\n\n" + group_rules
    if groups and progress:
        raw = await generate_point_drafts(
            prompt=draft_input,
            material=material,
            scope=scope,
            groups=groups,
            progress=progress,
            generate=timed_generate,
        )
    else:
        raw = await generate_validated(
            stage="traceable_case_names",
            inputs=generation_input,
            material=material,
            analysis=scope,
            point_revision=point_revision,
            generate=lambda text: timed_generate(text, "generate"),
        )
    for round_no in range(MAX_CORRECTIONS + 1):
        candidate = json.loads(raw)
        candidate["reviewStatus"] = "self_review_only"
        candidate.pop("reviewIssues", None)
        validate_traceable_points(candidate, material, scope)
        points = candidate["testPoints"]
        basis_points = points
        coverage_points = points
        revision_context = ""
        if previous is not None:
            selected = revision_scope(previous, candidate, issues)
            if not selected["changed"]:
                LOGGER.info(
                    "traceable_review_stopped task_id=%s run_id=%s reason=unchanged_revision",
                    execution.task_id if execution else "",
                    execution.run_id if execution else "",
                )
                candidate["reviewStatus"] = "independent_review_failed"
                candidate["reviewIssues"] = issues
                return finish(candidate)
            basis_points = selected["basis"]
            # Check the entire inventory against the current set, including renamed or removed witnesses.
            coverage_points = points if goals else selected["testPoints"]
            revision_context = "【平台限定的增量复核范围】\n" + json.dumps(
                {"changes": selected["changes"]}, ensure_ascii=False
            )
        review_mode = "incremental" if previous is not None else "full"
        batches = [
            basis_points[i : i + BATCH_SIZE] for i in range(0, len(basis_points), BATCH_SIZE)
        ]
        tasks = [("basis", batch) for batch in batches]
        # Large ledgers can exceed the model output limit even with compact IDs.
        # Every slice still sees the complete candidate and retains original goal IDs.
        windows = [dict(list(goals.items())[n : n + 160]) for n in range(0, len(goals), 160)] or [
            {}
        ]
        tasks.extend(("coverage", coverage_points) for _ in windows)
        ledgers: dict[int, dict] = {}
        slots = asyncio.Semaphore(execution.review_concurrency if execution else 4)

        async def review_one(index: int, phase: str, entries: list[dict]) -> list[dict]:
            async with slots:
                ledger = windows[index - len(batches)] if phase == "coverage" else {}
                risks = scope.get("risks", []) if ledger and index == len(batches) else []
                review_prompt = "\n\n".join(
                    [
                        f"本次审查类型：{phase}\n本次审查模式：{review_mode}",
                        "平台已提供完整审查输入并负责结构与引用校验。直接返回 JSON，不运行命令或重建文件。",
                        audit_rules,
                        review_rules,
                        delegation_rules,
                        (
                            "【独立覆盖清单】" + json.dumps(ledger, ensure_ascii=False)
                            if ledger
                            else ""
                        ),
                        "【冻结输入】\n" + evidence,
                        "【待审内容】\n" + json.dumps(entries, ensure_ascii=False),
                        "【历史意见，仅供重新核验】\n" + json.dumps(history, ensure_ascii=False),
                        revision_context if phase == "coverage" else "",
                    ]
                )
                limiter = execution.review_limiter if execution else None
                if limiter:
                    while not limiter.acquire(blocking=False):
                        await asyncio.sleep(0.05)
                try:

                    async def review_generate(prompt: str) -> Any:
                        return await timed_generate(prompt, f"audit-{round_no}-{phase}-{index}")

                    def check_scope(output: dict) -> None:
                        try:
                            _validate_review(output, phase, entries, material, scope)
                            if ledger:
                                account_for_goals(output, ledger, entries)
                            if risks:
                                risk_findings(output, risks, entries)
                        except OutputValidationError as exc:
                            raise ModelContractError(str(exc)) from exc

                    text = await generate_validated(
                        stage="risk_coverage"
                        if risks
                        else "coverage_review"
                        if ledger
                        else "traceable_case_audit",
                        inputs=review_prompt,
                        generate=review_generate,
                        post_validate=check_scope,
                    )
                finally:
                    if limiter:
                        limiter.release()
                result = json.loads(text)
                if ledger:
                    ledgers[index] = result
                return (
                    result["issues"]
                    + (risk_findings(result, risks, entries) if risks else [])
                    + (account_for_goals(result, ledger, entries) if ledger else [])
                )

        if progress:
            await progress.emit(
                status="reviewing", reviewRound=round_no + 1, issueCount=len(issues)
            )
        review_tasks = [
            asyncio.create_task(review_one(i, phase, data)) for i, (phase, data) in enumerate(tasks)
        ]
        try:
            results = await asyncio.gather(*review_tasks)
            if ledgers:
                mapping.clear()
                for index in sorted(ledgers):
                    for field in ("matches", "excluded", "riskMatches", "riskExclusions"):
                        mapping.setdefault(field, {}).update(ledgers[index].get(field, {}))
                account_for_goals(mapping, goals, coverage_points)
        except BaseException:
            for task in review_tasks:
                task.cancel()
            await asyncio.gather(*review_tasks, return_exceptions=True)
            raise
        prior_keys = {_finding_key(item) for item in issues}
        unique: dict[tuple, dict] = {}
        for result in results:
            for issue in result:
                key = _finding_key(issue)
                if key not in unique:
                    unique[key] = issue.copy()
                else:
                    for field in ("issue", "suggestion"):
                        if issue[field] not in unique[key][field].split("\n"):
                            unique[key][field] += "\n" + issue[field]
        issues = list(unique.values())
        LOGGER.info(
            "traceable_review_round task_id=%s run_id=%s round=%d points=%d calls=%d issues=%d incremental=%s basis_points=%d coverage_points=%d",
            execution.task_id if execution else "",
            execution.run_id if execution else "",
            round_no + 1,
            len(points),
            len(results),
            len(issues),
            previous is not None,
            len(basis_points),
            len(coverage_points),
        )
        if not issues:
            candidate["reviewStatus"] = "independent_reviewed"
            return finish(candidate)
        if round_no == MAX_CORRECTIONS or prior_keys == {_finding_key(item) for item in issues}:
            candidate["reviewStatus"] = "independent_review_failed"
            candidate["reviewIssues"] = issues
            return finish(candidate)
        # Resolved findings are not reintroduced into later review prompts.
        history = [{"round": round_no + 1, "issues": issues}]
        previous = candidate
        correction = "\n\n".join(
            [
                correction_input,
                "【当前候选】\n" + json.dumps(candidate, ensure_ascii=False),
                "【尚未解决的审查意见】\n" + json.dumps(history, ensure_ascii=False),
            ]
        )
        if progress:
            await progress.emit(status="revising", issueCount=len(issues))
        if point_revision is not None:
            point_revision = build_point_revision(point_revision["instruction"], candidate)
        raw = await generate_validated(
            stage="traceable_case_names",
            inputs=correction,
            material=material,
            analysis=scope,
            point_revision=point_revision,
            post_validate=lambda revised: preserve_unaffected(candidate, revised, issues),
            generate=lambda text: timed_generate(text, f"correct-{round_no}"),
        )
    raise AssertionError("unreachable")
