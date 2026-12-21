"""Manual edits preserve actual step identity and only remove deleted associations."""

import json
from copy import deepcopy

import pytest

from testing_agent.core.errors import AppError
from testing_agent.domain.acceptance_evidence import validate_evidence
from testing_agent.services.ai_task_output import validate_function_candidate_cases
from testing_agent.services.generation_artifact_validation import validate_generation_artifact


def candidate(stable=True):
    goal = dict(
        id="G1",
        context="编辑",
        action="提交",
        expected="保存成功",
        pointIds=["P1"],
        materialBlockIds=["B1"],
    )
    case = dict(
        case_id="C1",
        case_title="保存",
        case_module="编辑",
        test_steps=["提交"],
        expected_results=["保存成功"],
        sourcePoints=[dict(stage="case_names", pointId="P1")],
    )
    link = dict(
        caseId="C1",
        step=1,
        action="提交",
        expected="保存成功",
        assertionId="G1.1",
        assertion="成功",
    )
    if stable:
        case["stepIds"] = ["save"]
        link["stepId"] = "save"
    return goal, dict(
        cases=[case], acceptanceEvidence=[dict(goal, status="mapped", evidence=[link])]
    )


async def edit(goal, doc, previous):
    upstream = dict(testPoints=[dict(id="P1")], acceptanceCriteria=[goal])
    snapshot = dict(source={}, config=dict(caseNames=upstream))
    content, _ = await validate_generation_artifact(
        "function", "detailed_cases", json.dumps(doc), snapshot, editing=True, previous=previous
    )
    return json.loads(content)["acceptanceEvidence"][0]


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
        validate_evidence(doc, [goal])
    row = await edit(goal, doc, old)
    assert row["status"] == "mapped"
    assert row["evidence"][0]["step"] == 2
    assert row["evidence"][0]["action"] == "提交"


@pytest.mark.parametrize("stable", [True, False])
async def test_changed_text_cannot_retain_mapped_even_if_link_is_overwritten(stable):
    goal, old = candidate(stable)
    doc = deepcopy(old)
    doc["cases"][0]["expected_results"] = ["保存失败"]
    doc["acceptanceEvidence"][0]["evidence"][0]["expected"] = "保存失败"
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
        validate_evidence(dict(doc, acceptanceEvidence=[row]), [goal])


async def test_legacy_ambiguous_or_removed_step_needs_review():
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
    assert await edit(goal, dict(doc, acceptanceEvidence=[row]), old) == row
    old["cases"].append(dict(old["cases"][0], case_id="C2", case_title="另存"))
    links = old["acceptanceEvidence"][0]["evidence"]
    links.append(dict(links[0], caseId="C2", assertionId="G1.2"))
    row = await edit(goal, dict(old, cases=old["cases"][1:]), old)
    assert row["status"] == "mapped" and row["evidence"] == [dict(links[1], assertionId="G1.1")]
    doc = deepcopy(old)
    doc["cases"][0]["stepIds"] = ["different"]
    row = await edit(goal, doc, old)
    assert row["status"] == "needs_review" and row["evidence"][0]["caseId"] == "C2"


def test_exclusions_cannot_override_frozen_reason_or_change_core():
    goal, doc = candidate()
    row = doc["acceptanceEvidence"][0]
    row.update(status="excluded", evidence=[], exclusionReason="人工删除用例 C1")
    validate_evidence(doc, [goal])
    for changed in (dict(goal, expected="失败"), dict(goal, exclusionReason="上游已排除")):
        with pytest.raises(ValueError):
            validate_evidence(doc, [changed])
    row["exclusionReason"] = " "
    with pytest.raises(ValueError):
        validate_evidence(doc, [goal])


@pytest.mark.parametrize("step_ids", [[], [""], ["x", "x"], [None], "S1"])
def test_step_ids_are_checked_but_not_imported(step_ids):
    _, doc = candidate()
    case = doc["cases"][0]
    normalized = validate_function_candidate_cases([case])
    assert "stepIds" not in normalized[0]
    with pytest.raises(AppError):
        validate_function_candidate_cases([dict(case, stepIds=step_ids)])


@pytest.mark.parametrize("invalid", ["review", "source"])
async def test_all_links_checked_without_history_or_criteria(invalid):
    _, doc = candidate()
    doc.pop("acceptanceEvidence")
    if invalid == "review":
        doc["reviewIssues"] = [dict(caseIds=["C1", "deleted"])]
    else:
        doc["cases"][0]["sourcePoints"].append(dict(stage="case_names", pointId="unknown"))
    snapshot = dict(source={}, config=dict(caseNames=dict(testPoints=[dict(id="P1")])))
    with pytest.raises(AppError):
        await validate_generation_artifact("function", "detailed_cases", json.dumps(doc), snapshot)


async def test_legacy_unconfirmed_source_cannot_be_used_as_executable_coverage():
    goal, doc = candidate()
    item = dict(status="unconfirmed", text="成功提示待确认", materialBlockIds=["B1"])
    material = dict(functions=[dict(sections=[dict(items=[item])])])
    point = dict(id="P1", materialBlockIds=["B1"])
    upstream = dict(testPoints=[point], acceptanceCriteria=[goal])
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
    row = doc["acceptanceEvidence"][0]
    row["evidence"][0]["stepId"] = "wrong"
    with pytest.raises(ValueError):
        validate_evidence(doc, [goal])
    row["evidence"][0]["stepId"] = "save"
    with pytest.raises(ValueError):
        validate_evidence(doc, [dict(goal, needsReview=True)])


async def test_explicit_rebinding_requires_exact_new_step_pair():
    goal, old = candidate()
    old["acceptanceEvidence"][0].update(status="needs_review", reviewReason="复核")
    doc = deepcopy(old)
    doc["cases"][0].update(stepIds=["other"], test_steps=["确认"], expected_results=["成功"])
    row = doc["acceptanceEvidence"][0]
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
        acceptanceEvidence=[
            dict(goal, status="excluded", evidence=[], exclusionReason="删除用例 C1：范围缩小")
        ],
    )
    snapshot = dict(
        source={}, config=dict(caseNames=dict(acceptanceCriteria=[goal]), resultYaml=old)
    )
    result, _ = await validate_generation_artifact(
        "function", "detailed_cases", json.dumps(doc), snapshot
    )
    assert json.loads(result) == doc
    snapshot["config"].pop("resultYaml")
    with pytest.raises(AppError):
        await validate_generation_artifact("function", "detailed_cases", json.dumps(doc), snapshot)
