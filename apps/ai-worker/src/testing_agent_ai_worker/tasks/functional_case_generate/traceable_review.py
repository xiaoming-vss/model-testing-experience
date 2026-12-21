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

from .module_execution import ModuleProgress
from .point_drafts import PointDraftGroup, draft_groups, generate_point_drafts, merge_drafts
from .point_revision import PointRevision, revision_input
from .review_batches import review_batches
from .review_scope import revision_scope
from .validation import (
    context,
    generate_validated,
    validate_traceable_points,
)

PATCH_INSTRUCTION = (
    "只返回审查意见指向的修订点、新增点及 classification 允许归并的点，保留原编号。"
    "省略被指向的点表示删除。仅因归并纳入的点可直接省略，或只允许修改 module "
    "为同一条 classification 意见提及的另一已有模块，其余字段保持原样。"
    "其他未被意见指向的点请直接省略，由平台自动原样保留。不要返回全量测试点，不附加说明。"
)
MAX_CORRECTIONS = 1
BATCH_SIZE = 18
LOGGER = logging.getLogger("testing_agent_ai_worker")


def issue_owners(issues: list[dict]) -> set[str]:
    return {
        i["targetId"].rsplit(".a", 1)[0] if i.get("targetType") == "assertion" else i["targetId"]
        for i in issues
        if i["targetId"]
    }


def merge_correction(previous: dict, patch: dict, issues: list[dict]) -> dict:
    """Restore untouched points in their original order without asking the model to echo them."""
    affected = issue_owners(issues)
    updates = {p["id"]: p for p in patch["testPoints"]}
    merged = []
    for old in previous["testPoints"]:
        if old["id"] in updates:
            merged.append(updates.pop(old["id"]))
        elif old["id"] not in affected:
            merged.append(old)
    result = dict(previous, testPoints=[*merged, *updates.values()])
    preserve_unaffected(previous, result, issues)
    return result


def _regrouping_targets(points: list[dict], issues: list[dict]) -> dict[str, set[str]]:
    """Only pair existing labels mentioned together in one classification finding."""
    modules = {p["module"] for p in points}
    targets: dict[str, set[str]] = {}
    for issue in issues:
        if issue["kind"] != "classification":
            continue
        text = issue["issue"] + " " + issue["suggestion"]
        mentioned = {name for name in modules if name in text}
        if len(mentioned) >= 2:
            for name in mentioned:
                targets.setdefault(name, set()).update(mentioned - {name})
    return targets


def preserve_unaffected(previous: dict, revised: dict, issues: list[dict]) -> None:
    """Only review-targeted points can be deleted or edited by automatic correction."""
    affected = issue_owners(issues)
    targets = _regrouping_targets(previous["testPoints"], issues)

    def regrouped(old: dict, new: dict | None) -> bool:
        return (
            new is not None
            and new["module"] in targets.get(old["module"], ())
            and new == {**old, "module": new["module"]}
        )

    current = {p["id"]: p for p in revised["testPoints"]}
    lost = [
        p["id"]
        for p in previous["testPoints"]
        if p["id"] not in affected
        and current.get(p["id"]) != p
        and not regrouped(p, current.get(p["id"]))
    ]
    if lost:
        raise ModelContractError("自动修订须原样保留未被意见指向的测试点：" + "、".join(lost[:15]))


def coverage_hints(material: dict, scope: dict, points: list[dict]) -> dict:
    blocks = {b for p in points for b in p["materialBlockIds"]}
    blocks.update(b["blockId"] for b in scope.get("nonTestableBlocks", []))
    entries = {(oid, p["entry"]) for p in points for oid in p["testObjectIds"]}
    risks = {key for p in points for key in p["riskIds"]}
    return {
        "unreferencedBlocks": [
            b["id"] for b in material["materialBlocks"] if b["id"] not in blocks
        ],
        "unreferencedEntries": [
            dict(testObjectId=o["id"], entry=e)
            for o in scope["testObjects"]
            for e in o["entries"]
            if (o["id"], e) not in entries
        ],
        "unreferencedRisks": [r["id"] for r in scope["risks"] if r["id"] not in risks],
    }


def _finding_key(issue: dict) -> tuple:
    """Compare affected targets and typed evidence independently of wording."""
    return (
        issue["kind"],
        issue["targetType"],
        issue["targetId"],
        tuple((key, tuple(sorted(issue[key]))) for key in sorted(issue) if key.endswith("Ids")),
        issue["issue"] if issue["targetType"] == "missing" else "",
        # Combining different classification texts would authorize unrelated module pairs.
        (issue["issue"], issue["suggestion"]) if issue["kind"] == "classification" else (),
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
            progress=progress,
            issue_ids=parallel_draft and point_revision is None,
        )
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
    point_rules: tuple[str, str] | None,
    groups: list[PointDraftGroup],
    progress: ModuleProgress | None,
    issue_ids: bool,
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
            **({"instruction": point_revision["instruction"]} if point_revision else {}),
        },
        ensure_ascii=False,
    )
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
            inputs=revision_input(
                generation_input,
                json.dumps(point_revision["previous"], ensure_ascii=False),
                point_revision["instruction"],
                point_revision.get("attachment_note", ""),
            )
            if point_revision
            else generation_input,
            material=material,
            analysis=scope,
            point_revision=point_revision,
            generate=lambda text: timed_generate(text, "generate"),
        )
        if issue_ids:
            raw = merge_drafts([raw], material, scope)
    previous = {}
    for round_no in range(MAX_CORRECTIONS + 1):
        candidate = json.loads(raw)
        candidate["reviewStatus"] = "self_review_only"
        candidate.pop("reviewIssues", None)
        validate_traceable_points(candidate, material, scope)
        points = candidate["testPoints"]
        if progress:
            await progress.emit(
                status="reviewing", reviewRound=round_no + 1, issueCount=len(issues)
            )
        if round_no:
            selected = revision_scope(previous, candidate, issues)
            if not selected["changed"]:
                break
            tasks = [("targeted", selected["testPoints"], {"missing": selected["missing"]})]
        else:
            tasks = [("global_coverage", points, coverage_hints(material, scope, points))]
            tasks.extend(
                ("basis", points[i : i + BATCH_SIZE], {}) for i in range(0, len(points), BATCH_SIZE)
            )

        async def audit(index: int) -> list[dict]:
            phase, entries, hints = tasks[index]
            instructions = {
                "global_coverage": "查漏材料、入口、风险、边界及跨组重复（granularity）。同一功能域跨组分裂为近义模块时，报 classification 并在同一意见中列出原模块名与建议统一到的已有模块名。机器线索须独立判断。",
                "basis": "仅审查本批依据与断言粒度，重点检查虚构、示例当强制、假设当确认（unsupported）及过粗断言。",
                "targeted": "仅复核变更或新增测试点的依据和粒度，以及上轮 missing 是否已解决。",
            }
            compact = (
                [{k: v for k, v in p.items() if k != "basis"} for p in entries]
                if phase == "global_coverage"
                else entries
            )
            prompt = "\n\n".join(
                [
                    f"本次审查类型：{phase}",
                    audit_rules,
                    review_rules,
                    delegation_rules,
                    instructions[phase],
                    '只返回 {"issues": [...]}。',
                    "【冻结输入】\n" + evidence,
                    json.dumps(hints, ensure_ascii=False),
                    "【待审内容】\n" + json.dumps(compact, ensure_ascii=False),
                ]
            )

            def check(out: dict) -> None:
                if phase == "basis" and any(i["targetType"] == "missing" for i in out["issues"]):
                    raise ModelContractError("依据审查只能指向本批测试点或断言")
                if any(
                    i["targetType"] == "missing" and not i["materialBlockIds"]
                    for i in out["issues"]
                ):
                    raise ModelContractError("遗漏意见必须引用材料块")
                validate_traceable_points(
                    dict(candidate, testPoints=entries, reviewIssues=out["issues"]), material, scope
                )

            text = await generate_validated(
                stage="traceable_case_audit",
                inputs=prompt,
                generate=lambda text: timed_generate(text, f"audit-{round_no}-{phase}-{index}"),
                post_validate=check,
            )
            return json.loads(text)["issues"]

        results = await review_batches(range(len(tasks)), audit)
        LOGGER.info(
            "traceable_review_round task_id=%s run_id=%s round=%d calls=%d",
            execution.task_id if execution else "",
            execution.run_id if execution else "",
            round_no + 1,
            len(results),
        )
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
        if not issues:
            candidate["reviewStatus"] = "independent_reviewed"
            return json.dumps(candidate, ensure_ascii=False)
        if round_no == MAX_CORRECTIONS:
            break
        previous = candidate
        affected = issue_owners(issues)
        targets = _regrouping_targets(points, issues)
        local = dict(
            candidate,
            testPoints=[p for p in points if p["id"] in affected or p["module"] in targets],
        )
        module_objects: dict[str, set[str]] = {}
        for point in points:
            module_objects.setdefault(point["module"], set()).update(point["testObjectIds"])
        correction_parts = [correction_input]
        if point_revision is not None:
            point_revision = PointRevision(
                instruction=point_revision["instruction"], previous=candidate
            )
            correction_parts.append(
                "【用户确认口径（只读）】仅供审查意见指向的测试点摘录或保留 confirmedCriteria。"
                "不得据此修改未被审查意见指向的测试点，禁止再次执行优化要求。\n"
                + point_revision["instruction"]
            )
        correction = "\n\n".join(
            [
                *correction_parts,
                PATCH_INSTRUCTION,
                "新增点请避开已有编号：" + json.dumps([p["id"] for p in points]),
                "修订与新增测试点优先复用已有 module，同一测试对象或同义功能域不得另造模块名。"
                "\n【已有模块词表】\n"
                + json.dumps(
                    {name: sorted(ids) for name, ids in module_objects.items()},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
                "【当前候选】\n" + json.dumps(local, ensure_ascii=False),
                "【尚未解决的审查意见】\n" + json.dumps(issues, ensure_ascii=False),
            ]
        )
        if progress:
            await progress.emit(status="revising", issueCount=len(issues))
        raw = await generate_validated(
            stage="traceable_case_names",
            inputs=correction,
            repair_instruction=PATCH_INSTRUCTION,
            material=material,
            analysis=scope,
            point_revision=point_revision,
            post_validate=lambda revised: merge_correction(candidate, revised, issues),
            generate=lambda text: timed_generate(text, f"correct-{round_no}"),
        )
        raw = json.dumps(merge_correction(candidate, json.loads(raw), issues), ensure_ascii=False)
    candidate.update(reviewStatus="independent_review_failed", reviewIssues=issues)
    validate_traceable_points(candidate, material, scope)
    return json.dumps(candidate, ensure_ascii=False)
