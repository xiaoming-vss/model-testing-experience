"""Manual edits preserve actual step identity and only remove deleted associations."""

import json
from copy import deepcopy

import pytest
from support.requirement_versions import frozen_point

from testing_agent.core.errors import AppError
from testing_agent.domain.acceptance_evidence import validate_evidence
from testing_agent.services.ai_task_output import validate_function_candidate_cases
from testing_agent.services.generation_artifact_validation import validate_generation_artifact


def candidate(stable=True):
    goal = dict(assertionId="tp-1.a1", pointId="tp-1", check="保存成功", materialBlockIds=["B1"])
    case = dict(
        case_id="C1",
        case_title="保存",
        case_module="编辑",
        test_steps=["提交"],
        expected_results=["保存成功"],
        sourcePoints=[dict(stage="case_names", pointId="tp-1")],
    )
    link = dict(
        caseId="C1",
        step=1,
        action="提交",
        expected="保存成功",
    )
    if stable:
        case["stepIds"] = ["save"]
        link["stepId"] = "save"
    return goal, dict(
        cases=[case], assertionEvidence=[dict(goal, status="mapped", evidence=[link])]
    )


async def edit(goal, doc, previous):
    upstream = dict(testPoints=[frozen_point(goal)])
    snapshot = dict(source={}, config=dict(caseNames=upstream))
    content, _ = await validate_generation_artifact(
        "function", "detailed_cases", json.dumps(doc), snapshot, editing=True, previous=previous
    )
    return json.loads(content)["assertionEvidence"][0]


@pytest.mark.parametrize("stable", [True, False])
async def test_insert_moves_exact_pair_without_downgrading_coverage(stable):
    goal, old = candidate(stable)
    doc = deepcopy(old)
    case = doc["cases"][0]
    case["case_title"] = "保存配置"
    assert (await edit(goal, doc, old))["status"] == "mapped"
    case["test_steps"].insert(0, "打开页面")
    case["expected_results"].insert(0, "页面展示")
    if stable:
        case["stepIds"].insert(0, "open")
    with pytest.raises(ValueError):
        validate_evidence(doc, [frozen_point(goal)])
    row = await edit(goal, doc, old)
    assert row["status"] == "mapped"
    assert row["evidence"][0]["step"] == 2
    assert row["evidence"][0]["action"] == "提交"


@pytest.mark.parametrize("stable", [True, False])
async def test_changed_text_cannot_retain_mapped_even_if_link_is_overwritten(stable):
    goal, old = candidate(stable)
    doc = deepcopy(old)
    doc["cases"][0]["expected_results"] = ["保存失败"]
    doc["assertionEvidence"][0]["evidence"][0]["expected"] = "保存失败"
    row = await edit(goal, doc, old)
    assert row["status"] == "needs_review"
    assert row["evidence"][0]["reviewReason"]
    assert row["evidence"][0]["expected"] == "保存失败"


async def test_deleted_step_does_not_rebind_to_next_step_or_count_as_covered():
    goal, old = candidate()
    doc = deepcopy(old)
    doc["cases"][0].update(stepIds=["open"], test_steps=["打开页面"], expected_results=["已打开"])
    row = await edit(goal, doc, old)
    assert row["status"] == "needs_review" and row["reviewReason"] and not row["evidence"]
    with pytest.raises(ValueError):
        validate_evidence(dict(doc, assertionEvidence=[row]), [frozen_point(goal)])


async def test_ambiguous_or_removed_step_needs_review():
    goal, old = candidate(False)
    doc = deepcopy(old)
    doc["cases"][0].update(
        test_steps=["打开页面", "提交", "提交"], expected_results=["已打开", "保存成功", "保存成功"]
    )
    assert (await edit(goal, doc, old))["status"] == "needs_review"
    doc["cases"][0].update(test_steps=[], expected_results=[])
    row = await edit(goal, doc, old)
    assert not row["evidence"] and row["status"] == "needs_review"


async def test_case_deletion_excludes_only_its_last_condition():
    goal, old = candidate()
    doc = dict(old, cases=[])
    row = await edit(goal, doc, old)
    assert row["status"] == "excluded" and "C1" in row["exclusionReason"] and not row["evidence"]
    assert await edit(goal, dict(doc, assertionEvidence=[row]), old) == row
    old["cases"].append(dict(old["cases"][0], case_id="C2", case_title="另存"))
    links = old["assertionEvidence"][0]["evidence"]
    links.append(dict(links[0], caseId="C2"))
    row = await edit(goal, dict(old, cases=old["cases"][1:]), old)
    assert row["status"] == "mapped" and row["evidence"] == [links[1]]
    doc = deepcopy(old)
    doc["cases"][0]["stepIds"] = ["different"]
    row = await edit(goal, doc, old)
    assert row["status"] == "needs_review" and row["evidence"][0]["caseId"] == "C2"


def test_exclusions_cannot_override_frozen_reason_or_change_core():
    goal, doc = candidate()
    row = doc["assertionEvidence"][0]
    row.update(status="excluded", evidence=[], exclusionReason="人工删除用例 C1")
    validate_evidence(doc, [frozen_point(goal)])
    for changed in (dict(goal, check="失败"), dict(goal, exclusionReason="上游已排除")):
        with pytest.raises(ValueError):
            validate_evidence(doc, [frozen_point(changed)])
    row["exclusionReason"] = " "
    with pytest.raises(ValueError):
        validate_evidence(doc, [frozen_point(goal)])


@pytest.mark.parametrize("step_ids", [[], [""], ["x", "x"], [None], "S1"])
def test_step_ids_are_checked_but_not_imported(step_ids):
    _, doc = candidate()
    case = doc["cases"][0]
    normalized = validate_function_candidate_cases([case])
    assert "stepIds" not in normalized[0]
    with pytest.raises(AppError):
        validate_function_candidate_cases([dict(case, stepIds=step_ids)])


@pytest.mark.parametrize("invalid", ["review", "source"])
async def test_all_links_checked_without_history_or_evidence(invalid):
    goal, doc = candidate()
    doc.pop("assertionEvidence")
    if invalid == "review":
        doc["reviewIssues"] = [dict(caseIds=["C1", "deleted"])]
    else:
        doc["cases"][0]["sourcePoints"].append(dict(stage="case_names", pointId="unknown"))
    snapshot = dict(source={}, config=dict(caseNames=dict(testPoints=[frozen_point(goal)])))
    with pytest.raises(AppError):
        await validate_generation_artifact("function", "detailed_cases", json.dumps(doc), snapshot)


async def test_unconfirmed_source_cannot_be_used_as_executable_coverage():
    goal, doc = candidate()
    item = dict(status="unconfirmed", text="成功提示待确认", materialBlockIds=["B1"])
    material = dict(functions=[dict(sections=[dict(items=[item])])])
    point = dict(frozen_point(goal), materialBlockIds=["B1"])
    upstream = dict(testPoints=[point])
    snapshot = dict(source=dict(sourceContent=material), config=dict(caseNames=upstream))
    for refs in (["B1"], ["B1", "confirmed"]):
        point["materialBlockIds"] = refs
        with pytest.raises(AppError):
            await validate_generation_artifact(
                "function", "detailed_cases", json.dumps(doc), snapshot
            )
    point["confirmedCriteria"] = dict(expectedResult="保存成功")
    await validate_generation_artifact("function", "detailed_cases", json.dumps(doc), snapshot)


def test_generated_evidence_cannot_override_step_identity_or_claim_reviewed_goal():
    goal, doc = candidate()
    row = doc["assertionEvidence"][0]
    row["evidence"][0]["stepId"] = "wrong"
    with pytest.raises(ValueError):
        validate_evidence(doc, [frozen_point(goal)])
    row["evidence"][0]["stepId"] = "save"
    with pytest.raises(ValueError):
        validate_evidence(doc, [frozen_point(dict(goal, needsReview=True))])


async def test_explicit_rebinding_requires_exact_new_step_pair():
    goal, old = candidate()
    old["assertionEvidence"][0].update(status="needs_review", reviewReason="复核")
    doc = deepcopy(old)
    doc["cases"][0].update(stepIds=["other"], test_steps=["确认"], expected_results=["成功"])
    row = doc["assertionEvidence"][0]
    row.update(status="mapped")
    row.pop("reviewReason")
    link = row["evidence"][0]
    link.update(rebind=True, stepId="other")
    with pytest.raises(AppError):
        await edit(goal, doc, old)
    link.update(action="确认", expected="成功")
    saved = await edit(goal, doc, old)
    assert saved["status"] == "mapped" and "rebind" not in saved["evidence"][0]


async def test_revision_deleting_last_owner_can_publish_exclusion_only():
    goal, old = candidate()
    doc = dict(
        cases=[],
        assertionEvidence=[
            dict(goal, status="excluded", evidence=[], exclusionReason="删除用例 C1：范围缩小")
        ],
    )
    snapshot = dict(
        source={}, config=dict(caseNames=dict(testPoints=[frozen_point(goal)]), resultYaml=old)
    )
    result, _ = await validate_generation_artifact(
        "function", "detailed_cases", json.dumps(doc), snapshot
    )
    assert json.loads(result) == doc
    snapshot["config"].pop("resultYaml")
    with pytest.raises(AppError):
        await validate_generation_artifact("function", "detailed_cases", json.dumps(doc), snapshot)


@pytest.mark.parametrize("with_history", [False, True])
async def test_delete_case_reconciles_exclusive_shared_and_review_links(with_history):
    exclusive, old = candidate()
    shared = dict(exclusive, assertionId="tp-1.a2")
    other = dict(old["cases"][0], case_id="C2", case_title="另一条用例")
    old["cases"].append(other)
    first = old["assertionEvidence"][0]["evidence"][0]
    old["assertionEvidence"].append(
        dict(
            shared,
            status="mapped",
            evidence=[
                first,
                dict(first, caseId="C2"),
            ],
        )
    )
    old["reviewIssues"] = [dict(caseIds=["C1"]), dict(caseIds=["C2"])]
    config = dict(caseNames=dict(testPoints=[frozen_point(exclusive, shared)]))
    if with_history:
        original = dict(caseId="H1", caseSnapshotId="frozen")
        config["historyCasePlanning"] = dict(currentCases=[original])
        old["historicalCaseFindings"] = [
            dict(
                origin="current",
                decision="reuse",
                original=original,
                **original,
                pointRefs=[dict(stage="case_names", pointId="tp-1")],
            )
        ]
        old["reviewIssues"].append(dict(caseIds=["H1"]))
    doc = deepcopy(old)
    doc["cases"].pop(0)

    async def save():
        result, _ = await validate_generation_artifact(
            "function",
            "detailed_cases",
            json.dumps(doc),
            dict(source={}, config=config),
            editing=True,
            previous=old,
        )
        return json.loads(result)

    with pytest.raises(AppError):
        await save()
    doc["reviewIssues"].pop(0)
    doc["cases"][0]["sourcePoints"].append(dict(stage="case_names", pointId="unknown"))
    with pytest.raises(AppError):
        await save()
    doc["cases"][0]["sourcePoints"].pop()
    saved = await save()
    assert saved["reviewIssues"] == old["reviewIssues"][1:]
    excluded, retained = saved["assertionEvidence"]
    assert (
        excluded["status"] == "excluded"
        and not excluded["evidence"]
        and "C1" in excluded["exclusionReason"]
    )
    assert retained["status"] == "mapped" and retained["evidence"] == [dict(first, caseId="C2")]
    if with_history:
        assert saved["historicalCaseFindings"] == old["historicalCaseFindings"]


@pytest.mark.parametrize("stable", [False, True])
async def test_step_reorder_and_removal_round_trip(stable):
    goal, old = candidate(stable)
    case = old["cases"][0]
    case.update(test_steps=["提交", "查看"], expected_results=["保存成功", "查看记录"])
    if stable:
        case["stepIds"].append("read")
    doc = deepcopy(old)
    for field in ("test_steps", "expected_results", "stepIds"):
        if field in doc["cases"][0]:
            doc["cases"][0][field].reverse()
    moved = await edit(goal, doc, old)
    assert moved["status"] == "mapped" and moved["evidence"][0]["step"] == 2
    doc["assertionEvidence"] = [moved]
    deleted = deepcopy(doc)
    for field in ("test_steps", "expected_results", "stepIds"):
        if field in deleted["cases"][0]:
            deleted["cases"][0][field].pop()
    lost = await edit(goal, deleted, doc)
    assert lost["status"] == "needs_review" and not lost["evidence"] and lost["reviewReason"]


@pytest.mark.parametrize("decision", ["reuse", "modify"])
def test_historical_requires_matching_point_and_covered_assertion(decision):
    goal, doc = candidate()
    doc["assertionEvidence"][0].update(status="historical", evidence=[], historicalCaseId="H1")
    finding = dict(
        caseId="H1",
        decision=decision,
        pointRefs=[dict(stage="case_names", pointId="tp-1")],
        coveredAssertionIds=["tp-1.a1"],
    )
    doc["historicalCaseFindings"] = [finding]
    validate_evidence(doc, [frozen_point(goal)])
    for change in (
        dict(coveredAssertionIds=["tp-1.a2"]),
        dict(pointRefs=[]),
        dict(decision="invalidate"),
        dict(caseId="other"),
    ):
        with pytest.raises(ValueError):
            validate_evidence(
                dict(doc, historicalCaseFindings=[dict(finding, **change)]), [frozen_point(goal)]
            )


def test_evidence_requires_one_row_per_frozen_assertion_and_point():
    goal, doc = candidate()
    other = dict(goal, assertionId="tp-1.a2")
    point = frozen_point(goal, other)
    row = doc["assertionEvidence"][0]
    for patch in (
        dict(),
        dict(assertionId="tp-1.a2", pointId="tp-2"),
        dict(assertionId="tp-1.a2", check="篡改"),
    ):
        with pytest.raises(ValueError):
            validate_evidence(dict(doc, assertionEvidence=[row, dict(row, **patch)]), [point])
    validate_evidence(dict(doc, assertionEvidence=[row, dict(row, assertionId="tp-1.a2")]), [point])


def test_pending_point_lists_only_its_non_excluded_assertions():
    from testing_agent.domain.functional_coverage import validate_pending

    _, doc = candidate()
    pending = dict(pointId="tp-2", assertionId="tp-2.a1", check="撤回", materialBlockIds=["B2"])
    excluded = dict(pending, assertionId="tp-2.a2", exclusionReason="超出范围")
    point = dict(frozen_point(pending, excluded), title="撤回")
    points = dict(testPoints=[point])
    dispute = dict(
        pointId="tp-2", title="撤回", assertionIds=["tp-2.a1"], origin="review", reason="未明确"
    )
    doc["pendingTestPoints"] = [dispute]
    doc["assertionEvidence"].extend(
        [
            dict(pending, status="pending", evidence=[]),
            dict(excluded, status="excluded", evidence=[]),
        ]
    )
    validate_pending(doc, {}, points)
    dispute["assertionIds"].append("tp-2.a2")
    with pytest.raises(ValueError):
        validate_pending(doc, {}, points)
    dispute["assertionIds"].pop()
    for patch in (dict(status="mapped"), dict(status="excluded", exclusionReason="跳过")):
        doc["assertionEvidence"][1].update(patch)
        with pytest.raises(ValueError):
            validate_pending(doc, {}, points)
