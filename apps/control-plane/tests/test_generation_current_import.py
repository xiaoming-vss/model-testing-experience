"""Current-source import previews and commits are atomic and idempotent."""

import json
from copy import deepcopy
from uuid import uuid4

import pytest
from pydantic import ValidationError
from support.ai_execution import AsyncSessionAdapter
from support.ai_execution import db as db  # noqa: F401
from support.database_read_paths import database  # noqa: F401
from support.generation import generation_services
from support.generation_candidate_graph import ROOT
from support.generation_import_seed import seed_import_graph

from testing_agent.core.errors import AppError
from testing_agent.domain.generation_content_hash import generation_content_hash
from testing_agent.domain.generation_root_fingerprints import fingerprint_generation_basis
from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.models.ai_generate_import import AiGenerateImport, AiGenerateImportRequest
from testing_agent.models.function_test_case import FunctionTestCase
from testing_agent.models.function_test_suite import FunctionTestSuite
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    AiGenerationStageContent,
)
from testing_agent.repositories.ai_generate_task import AiGenerateTaskRepository
from testing_agent.repositories.function_history_changes import imported_function_keys
from testing_agent.repositories.generation_current_chain import delete_chain_storage_for_task
from testing_agent.schemas.generation_candidates import (
    CurrentImportPreviewRequest,
    CurrentImportRequest,
)
from testing_agent.services.generation_current_import import CurrentImportCoordinator

SECRET = "test-only-preview-signing-key-32-bytes"
OUTPUT = """cases:
  - module: 登录
    title: 已有用例
    preconditions: 已注册
    steps: 输入密码
    expected_results: 进入首页
    priority: P0
    case_type: smoke
  - module: 注册
    title: 创建账号
    steps: 填写资料
    expected_results: 创建成功
"""


def setup(sync, *, conflict, history=None, output=OUTPUT, external=False):
    seed_import_graph(sync)
    candidate = sync.query(AiGenerationCandidate).filter_by(candidate_id="d").one()
    slot = sync.query(AiGenerationStageContent).filter_by(stage_id="stage-d").one()
    source_snapshot = deepcopy(candidate.source_snapshot_json)
    source_snapshot["source"]["instruction"] = "SECRET-PROMPT"
    source_snapshot["source"]["bindings"] = [{"accessToken": "SECRET-TOKEN"}]
    if external:
        source_snapshot["external"] = {"source": "agent"}
    if history:
        source_snapshot.setdefault("config", {})["historyCasePlanning"] = history
    basis = fingerprint_generation_basis(
        kind="function",
        stage="detailed_cases",
        input_snapshot=source_snapshot,
        roots=(ROOT,),
        lineage_hash=candidate.lineage_hash,
        attachment_hashes={},
    )
    for item in (candidate, slot):
        item.content = output
        item.format = "yaml"
        item.content_hash = generation_content_hash(output, "yaml")
        item.basis_hash = basis
        item.source_snapshot_json = deepcopy(source_snapshot)
    if conflict:
        sync.add(FunctionTestSuite(suite_id="suite-login", requirement_id="req", name="登录"))
        sync.flush()
        sync.add(
            FunctionTestCase(case_id="old", suite_id="suite-login", title="已有用例", module="登录")
        )
    sync.commit()
    session = AsyncSessionAdapter(sync)
    bundle = generation_services(AiGenerateTaskRepository(session))
    return session, CurrentImportCoordinator(bundle.access, bundle.api_importer)


async def preview(coordinator, keys=None):
    return await coordinator.preview(
        requirement_id="req",
        kind="function",
        stage="detailed_cases",
        current_token="current-d",
        target_id="",
        actor_id="u",
        current_root_hashes={ROOT.key: ROOT.content_hash},
        secret=SECRET,
        now=100,
        selected_function_keys=keys,
    )


def request(preview, *, confirm, request_id=None, keys=None):
    return CurrentImportRequest(
        expected_current_token=preview.current_token,
        expected_lineage_hash=preview.full_lineage_hash,
        preview_token=preview.preview_token,
        request_id=request_id or uuid4(),
        confirm_overwrite=confirm,
        selected_function_keys=keys,
    )


async def execute(coordinator, body, **overrides):
    params = dict(
        requirement_id="req",
        kind="function",
        stage="detailed_cases",
        request=body,
        actor_id="u",
        current_root_hashes={ROOT.key: ROOT.content_hash},
        secret=SECRET,
        now=101,
    )
    return await coordinator.execute(**{**params, **overrides})


@pytest.mark.parametrize("schema", [CurrentImportPreviewRequest, CurrentImportRequest])
def test_function_selection_request_contract(schema):
    fields = {"expectedCurrentToken": "current"}
    if schema is CurrentImportRequest:
        fields.update(expectedLineageHash="hash", previewToken="token", requestId=uuid4())
    for selection in ({}, {"selectedFunctionKeys": None}):
        body = schema.model_validate({**fields, **selection})
        assert "selectedFunctionKeys" not in body.model_dump(by_alias=True)
    for invalid in ([], [""], ["x" * 129], "new:0"):
        with pytest.raises(ValidationError):
            schema.model_validate({**fields, "selectedFunctionKeys": invalid})


async def test_conflict_preview_and_atomic_multi_target_import_replay(database):  # noqa: F811
    sync, _, _ = database
    session, coordinator = setup(sync, conflict=True)
    view = await preview(coordinator)
    assert view.requires_confirmation and len(view.conflicts) == 1
    assert view.preview_expires_at == 700
    assert sync.query(FunctionTestSuite).count() == 1
    assert sync.query(AiGenerateImport).count() == 0
    sync.commit()
    request_id = uuid4()
    denied = await execute(coordinator, request(view, confirm=False, request_id=request_id))
    assert denied["requiresConfirmation"] and not denied["imported"]
    sync.commit()
    assert sync.query(AiGenerateImportRequest).count() == 0
    assert sync.query(FunctionTestSuite).count() == 1
    body = request(view, confirm=True, request_id=request_id)
    result = await execute(coordinator, body)
    sync.commit()
    assert result["imported"] and not result["replayed"] and len(result["importRecords"]) == 2
    assert sync.query(FunctionTestSuite).count() == 2 and sync.query(FunctionTestCase).count() == 2
    receipts = sync.query(AiGenerateImport).all()
    assert len(receipts) == 2 and all(item.content == OUTPUT for item in receipts)
    assert all("SECRET-" not in str(item.source_snapshot_json) for item in receipts)
    assert all(item.source_snapshot_json["importedKeys"] == ["new:0", "new:1"] for item in receipts)
    assert all(
        item.source_candidate_id == "d" and item.lineage_hash == view.full_lineage_hash
        for item in receipts
    )
    assert {item.effective_import_id for item in sync.query(FunctionTestSuite).all()} == {
        item.import_id for item in receipts
    }
    replay = await execute(coordinator, body, current_root_hashes={})
    sync.commit()
    assert replay["replayed"] and replay["importRecords"] == result["importRecords"]
    assert sync.query(AiGenerateImport).count() == 2 and sync.query(FunctionTestCase).count() == 2
    with pytest.raises(AppError, match="请求标识"):
        await execute(coordinator, body.model_copy(update={"confirm_overwrite": False}))
    sync.rollback()
    await delete_chain_storage_for_task(session, task_id="task")
    sync.commit()
    assert sync.query(AiGenerationCandidate).filter_by(candidate_id="d").count() == 0
    assert sync.query(AiGenerateImport).count() == 2 and sync.query(FunctionTestCase).count() == 2
    retained = sync.query(AiGenerateImport).first().source_snapshot_json["upstreamOutputs"]
    assert {item["content"] for item in retained} == {"content-m", "content-a", "content-p"}
    replay_after_cleanup = await execute(coordinator, body, current_root_hashes={})
    assert replay_after_cleanup["replayed"]
    assert replay_after_cleanup["importRecords"] == result["importRecords"]
    read_only_replay = await coordinator.replay(
        requirement_id="req", kind="function", stage="detailed_cases", request=body, actor_id="u"
    )
    assert read_only_replay == replay_after_cleanup
    with pytest.raises(AppError, match="请求标识"):
        await coordinator.replay(
            requirement_id="req",
            kind="function",
            stage="detailed_cases",
            request=body,
            actor_id="other",
        )
    assert (
        await coordinator.replay(
            requirement_id="req",
            kind="function",
            stage="detailed_cases",
            request=body.model_copy(update={"request_id": uuid4()}),
            actor_id="u",
        )
        is None
    )


async def test_empty_target_preview_never_creates_suites(database):  # noqa: F811
    sync, _, _ = database
    _, coordinator = setup(sync, conflict=False)
    view = await preview(coordinator)
    assert not view.requires_confirmation and view.conflicts == []
    assert sync.query(FunctionTestSuite).count() == 0
    assert sync.query(AiGenerateImportRequest).count() == 0


async def test_target_change_or_stale_source_prevents_all_writes(database):  # noqa: F811
    sync, _, _ = database
    _, coordinator = setup(sync, conflict=True)
    view = await preview(coordinator)
    sync.commit()
    sync.query(FunctionTestCase).filter_by(case_id="old").one().title = "modified"
    sync.commit()
    with pytest.raises(SourceClosureError, match="concurrent_change"):
        await execute(coordinator, request(view, confirm=True))
    sync.commit()
    assert sync.query(AiGenerateImportRequest).count() == 0
    assert sync.query(FunctionTestSuite).count() == 1
    assert sync.query(FunctionTestCase).count() == 1


@pytest.mark.parametrize(
    ("kind", "stage", "output"),
    [
        (
            "api",
            "generate",
            """cases:
  - name: login
    method: GET
    urlTemplate: /login
    bodyType: none
""",
        ),
        (
            "ui",
            "ui_yaml",
            """- name: Login
  enabled: true
  orderNo: 1
  stepsJson:
  - orderNo: 1
    stepName: Open
    keyword: open
    operationValue: https://example.test/
    continueOnFailure: false
    enabled: true
""",
        ),
    ],
)
async def test_api_and_ui_import_use_current_without_attempt_dependency(
    database,  # noqa: F811
    kind,
    stage,
    output,
):
    from support.generation_import_seed import seed_api_or_ui_import_graph

    from testing_agent.models.api_case import ApiCase
    from testing_agent.models.api_collection import ApiCollection
    from testing_agent.models.ui_test_case import UiTestCase
    from testing_agent.models.ui_test_suite import UiTestSuite

    sync, _, _ = database
    root = seed_api_or_ui_import_graph(sync, kind, output)
    if kind == "api":
        sync.add(
            ApiCollection(collection_id="target", project_id="p", requirement_id="req", name="api")
        )
    else:
        sync.add(UiTestSuite(suite_id="target", project_id="p", name="ui"))
        sync.add(FunctionTestSuite(suite_id="function", requirement_id="req", name="登录"))
        sync.flush()
        sync.add(FunctionTestCase(case_id="functional-case", suite_id="function", title="Login"))
    sync.commit()
    session = AsyncSessionAdapter(sync)
    bundle = generation_services(AiGenerateTaskRepository(session))
    coordinator = CurrentImportCoordinator(bundle.access, bundle.api_importer)
    view = await coordinator.preview(
        requirement_id="req",
        kind=kind,
        stage=stage,
        current_token="api-current-2" if kind == "api" else "ui-current-0",
        target_id="target" if kind == "api" else "",
        actor_id="u",
        current_root_hashes={root.key: root.content_hash},
        secret=SECRET,
        now=100,
    )
    assert not view.requires_confirmation
    assert sync.query(ApiCase if kind == "api" else UiTestCase).count() == 0
    sync.commit()
    body = CurrentImportRequest(
        expected_current_token=view.current_token,
        expected_lineage_hash=view.full_lineage_hash,
        preview_token=view.preview_token,
        request_id=uuid4(),
        target_id="target" if kind == "api" else "",
    )
    result = await coordinator.execute(
        requirement_id="req",
        kind=kind,
        stage=stage,
        request=body,
        actor_id="u",
        current_root_hashes={root.key: root.content_hash},
        secret=SECRET,
        now=101,
    )
    sync.commit()
    assert result["imported"] and len(result["importRecords"]) == 1
    receipt = sync.query(AiGenerateImport).one()
    assert receipt.source_attempt_id is None and receipt.source_candidate_id == (
        "api-candidate-2" if kind == "api" else "ui-candidate-0"
    )
    assert sync.query(ApiCase if kind == "api" else UiTestCase).count() == 1
    if kind == "api":
        assert sync.query(ApiCollection).one().effective_import_id == receipt.import_id
    else:
        assert receipt.target_type == "ui_case_library" and receipt.target_id == "p"


async def test_import_failure_after_receipts_rolls_back_all_targets(database, monkeypatch):  # noqa: F811
    from testing_agent.services import generation_current_import as current_import

    sync, _, _ = database
    _, coordinator = setup(sync, conflict=True)
    view = await preview(coordinator)
    sync.commit()
    previous_content = deepcopy(
        sync.query(FunctionTestCase).filter_by(case_id="old").one().content_json
    )
    original = current_import.record_current_import

    async def fail_after_receipts(*args, **kwargs):
        await original(*args, **kwargs)
        raise RuntimeError("simulated receipt failure")

    monkeypatch.setattr(current_import, "record_current_import", fail_after_receipts)
    with pytest.raises(RuntimeError, match="simulated"):
        await execute(coordinator, request(view, confirm=True))
    sync.commit()  # Catching a failure must not make a partial import committable.
    assert sync.query(FunctionTestSuite).count() == 1
    assert sync.query(FunctionTestCase).count() == 1
    assert (
        sync.query(FunctionTestCase).filter_by(case_id="old").one().content_json == previous_content
    )
    assert sync.query(AiGenerateImportRequest).count() == 0
    assert sync.query(AiGenerateImport).count() == 0


def history_candidate(sync, *, new_count=1, hold=False, legacy=False):
    from testing_agent.domain.historical_test_case_artifacts import (
        VERIFICATION_BATCH_INPUT,
        VERIFICATION_RUN_INPUT,
        VERIFICATION_RUN_RESULT,
        verification_run_header,
    )
    from testing_agent.services.historical_test_case_inputs import freeze_historical_case

    sync.add(FunctionTestSuite(suite_id="past", requirement_id="other", name="登录"))
    sync.flush()
    originals = {}
    findings = []
    drafts = []
    rows = []
    keys = []
    identity = dict(requirementId="req", materialSnapshotId="material", impactResultId="relation")
    reference = dict(batchId="batch-1", impactId="rule")
    for i, decision in enumerate(["modify", "invalidate", "reuse", "modify"]):
        key = f"case-{i}"
        case = FunctionTestCase(
            case_id=key,
            suite_id="past",
            module="登录",
            title=f"密码登录{i}",
            content_json={
                "preconditions": [],
                "steps": [{"action": "输入密码", "expected": "进入首页"}],
            },
        )
        sync.add(case)
        old = freeze_historical_case(case, "other")
        originals[key] = old
        finding = dict(
            caseId=key,
            caseSnapshotId=old["caseSnapshotId"],
            decision=decision,
            reason="登录规则调整",
            evidence=[dict(kind="step", position=1)],
            modificationHint="增加验证码" if decision == "modify" else None,
            needsFullCase=False,
        )
        findings.append(finding)
        row = dict(**finding, **reference, original=old, title=case.title, pointRefs=[])
        if decision == "modify":
            draft = dict(
                caseId=key,
                title=f"验证码登录{i}",
                module="登录",
                preconditions=[],
                steps=[dict(action="填写验证码", expected="登录成功")],
            )
            drafts.append(draft)
            row["draft"] = draft
        if legacy:
            row.pop("original")
            row.pop("draft", None)
        rows.append(row)
        if i != 3:
            keys.append("history:" + key)
    batch = {
        **verification_run_header(VERIFICATION_BATCH_INPUT, identity),
        "batchId": "batch-1",
        "impact": dict(
            impactId="rule",
            ruleEffect="changed",
            scope=dict(roles=[], states=[], conditions=[]),
            previousRule="密码登录",
            currentRule="验证码登录",
            changeSummary="登录增加验证码",
        ),
        "candidateCases": [old for old in originals.values()],
    }
    frozen = {
        **verification_run_header(VERIFICATION_RUN_INPUT, identity),
        "schemaVersion": "0.3",
        "batches": [batch],
        "fullCases": originals,
        "reviewContext": dict(
            confirmedItems={"rule": "登录增加验证码"}, caseImpacts={k: ["rule"] for k in originals}
        ),
    }
    first = {
        **verification_run_header("historical_test_case_verification", identity),
        **reference,
        "schemaVersion": "0.2",
        "caseFindings": findings,
        "supplementalPoints": [],
    }
    result = {
        **verification_run_header(VERIFICATION_RUN_RESULT, identity),
        "schemaVersion": "0.3",
        "drafts": drafts,
        "batches": [dict(firstPass=first, fullCasePass=None)],
    }
    cases = [
        dict(module="注册", title="创建账号", steps="填写资料", expected_results="创建成功"),
        dict(module="注册", title="重复注册", steps="提交", expected_results="账号已存在"),
    ][:new_count]
    keys.extend(f"new:{i}" for i in range(new_count))
    history = dict(input=frozen, verification=result)
    if hold:
        history["currentCases"] = []
        rows[1].update(
            decision="needs_confirmation",
            retentionReview={"hold": True, "reason": "目标仍有迁移可能", "evidence": []},
        )
        keys.remove("history:case-1")
    session, coordinator = setup(
        sync,
        conflict=False,
        history=history,
        output=json.dumps(dict(cases=cases, historicalCaseFindings=rows), ensure_ascii=False),
    )
    return session, coordinator, keys


@pytest.mark.parametrize("new_count", [1, 0])
async def test_selected_history_only_and_mixed_import(database, new_count):  # noqa: F811
    sync, _, _ = database
    session, coordinator, keys = history_candidate(sync, new_count=new_count)
    with pytest.raises(AppError, match="请选择要导入的用例变更") as missing:
        await preview(coordinator)
    assert missing.value.http_code == 400
    sync.rollback()
    view = await preview(coordinator, keys)
    assert sync.query(FunctionTestCase).filter_by(case_id="case-0").one().title == "密码登录0"
    assert sync.query(FunctionTestCase).filter_by(case_id="case-1").one().invalidated_at is None
    sync.commit()
    body = request(view, confirm=False, keys=keys)
    result = await execute(coordinator, body)
    sync.commit()
    assert result["imported"]
    assert sync.query(FunctionTestCase).filter_by(case_id="case-0").one().title == "验证码登录0"
    assert (
        sync.query(FunctionTestCase)
        .filter_by(case_id="case-0")
        .one()
        .content_json["steps"][0]["action"]
        == "填写验证码"
    )
    assert sync.query(FunctionTestCase).filter_by(case_id="case-1").one().invalidated_at
    assert sync.query(FunctionTestCase).filter_by(case_id="case-2").one().title == "密码登录2"
    assert sync.query(FunctionTestCase).filter_by(case_id="case-3").one().title == "密码登录3"
    assert sync.query(FunctionTestCase).count() == 4 + new_count
    assert await imported_function_keys(session, "req", "d") == sorted(keys)
    assert (await execute(coordinator, body))["replayed"]
    with pytest.raises(AppError, match="部分用例已导入") as duplicate:
        await preview(coordinator, keys)
    assert duplicate.value.http_code == 409


async def test_stale_history_and_tampered_selection_rejected(database):  # noqa: F811
    sync, _, _ = database
    _, coordinator, keys = history_candidate(sync)
    view = await preview(coordinator, keys)
    sync.commit()
    body = request(view, confirm=False, keys=keys)
    with pytest.raises(SourceClosureError, match="concurrent_change"):
        await execute(
            coordinator,
            body.model_copy(update={"selected_function_keys": [*keys, "history:case-3"]}),
        )
    sync.rollback()
    sync.query(FunctionTestCase).filter_by(case_id="case-1").one().title = "其他人已修改"
    sync.commit()
    with pytest.raises(AppError):
        await execute(coordinator, body)
    sync.commit()
    assert sync.query(AiGenerateImport).count() == 0
    assert sync.query(FunctionTestCase).count() == 4
    assert sync.query(FunctionTestCase).filter_by(case_id="case-0").one().title == "密码登录0"


async def test_held_invalidation_cannot_be_selected_even_in_bulk(database):  # noqa: F811
    sync, _, _ = database
    _, coordinator, keys = history_candidate(sync, hold=True)
    with pytest.raises(AppError):
        await preview(coordinator, [*keys, "history:case-1"])
    sync.rollback()
    view = await preview(coordinator, keys)
    sync.commit()
    result = await execute(coordinator, request(view, confirm=False, keys=keys))
    sync.commit()
    assert result["imported"]
    assert sync.query(FunctionTestCase).filter_by(case_id="case-1").one().invalidated_at is None


@pytest.mark.parametrize("mode", ["reuse", "same_suite", "stale", "overwrite", "modified"])
async def test_formal_library_is_reference_only(database, mode):  # noqa: F811
    from testing_agent.services.historical_test_case_inputs import freeze_historical_case

    sync, _, _ = database
    sync.add(FunctionTestSuite(suite_id="current", requirement_id="req", name="注册"))
    sync.flush()
    case = FunctionTestCase(
        case_id="existing",
        suite_id="current",
        module="注册",
        title="已注册",
        content_json={
            "preconditions": [],
            "steps": [{"action": "输入账号", "expected": "提示已注册"}],
        },
    )
    sync.add(case)
    sync.flush()
    original = freeze_historical_case(case, "req")
    entry = dict(
        origin="current",
        caseId=case.case_id,
        caseSnapshotId=original["caseSnapshotId"],
        original=original,
        decision="modify" if mode == "modified" else "reuse",
        pointRefs=[{"stage": "case_names", "pointId": "tp-1"}],
    )
    keys = ["history:existing"]
    cases = []
    if mode in ("overwrite", "same_suite"):
        cases = [
            dict(
                module="注册",
                title=case.title if mode == "overwrite" else "创建账号",
                steps="确认",
                expected_results="创建成功",
            )
        ]
        keys.append("new:0")
    _, coordinator = setup(
        sync,
        conflict=False,
        history={"currentCases": [original]},
        output=json.dumps(dict(cases=cases, historicalCaseFindings=[entry]), ensure_ascii=False),
    )
    if mode in ("overwrite", "modified"):
        with pytest.raises(AppError):
            await preview(coordinator, keys)
        return
    view = await preview(coordinator, keys)
    sync.commit()
    body = request(view, confirm=False, keys=keys)
    if mode == "stale":
        case.title = "手动修改"
        sync.commit()
        with pytest.raises(SourceClosureError):
            await execute(coordinator, body)
        return
    result = await execute(coordinator, body)
    sync.commit()
    assert result["imported"] and "existing" not in result["changedCaseIds"]
    receipt = sync.query(AiGenerateImport).one()
    assert receipt.source_snapshot_json["reusedCaseIds"] == ["existing"]
    assert sync.query(FunctionTestCase).count() == 1 + len(cases)
    assert freeze_historical_case(case, "req") == original


async def test_legacy_findings_with_v03_verification_are_read_only(database):  # noqa: F811
    sync, _, _ = database
    _, coordinator, keys = history_candidate(sync, legacy=True)
    with pytest.raises(AppError):
        await preview(coordinator, keys)
    sync.rollback()
    view = await preview(coordinator, ["new:0"])
    sync.commit()
    body = request(view, confirm=False, keys=["new:0"])
    assert (await execute(coordinator, body))["imported"]
    assert sync.query(FunctionTestCase).filter_by(title="创建账号").count() == 1
    assert sync.query(FunctionTestCase).filter_by(case_id="case-0").one().title == "密码登录0"
    assert sync.query(FunctionTestCase).filter_by(case_id="case-1").one().invalidated_at is None


async def test_external_case_ids_are_local_to_the_candidate(database):  # noqa: F811
    from uuid import UUID

    sync, _, _ = database
    output = OUTPUT.replace("title: 创建账号", "title: 创建账号\n    case_id: local/1")
    _, coordinator = setup(sync, conflict=True, output=output, external=True)
    view = await preview(coordinator)
    sync.commit()
    result = await execute(coordinator, request(view, confirm=True))
    assert result["imported"]
    assert UUID(sync.query(FunctionTestCase).filter_by(title="创建账号").one().case_id).version == 4
    assert sync.query(FunctionTestCase).filter_by(title="已有用例").one().case_id == "old"


async def test_step_identity_is_candidate_only_during_preview_and_import(database):  # noqa: F811
    sync, _, _ = database
    case = dict(
        case_id="C1",
        case_module="配置",
        case_title="保存配置",
        test_steps=["提交"],
        expected_results=["保存成功"],
        stepIds=["save"],
    )
    _, coordinator = setup(sync, conflict=False, output=json.dumps({"cases": [case]}))
    view = await preview(coordinator)
    assert not view.requires_confirmation
    sync.commit()
    assert (await execute(coordinator, request(view, confirm=True)))["imported"]
    sync.commit()
    assert sync.query(FunctionTestCase).one().content_json["steps"] == [
        {"action": "提交", "expected": "保存成功"}
    ]


async def test_mixed_batches_aggregate_keys_and_replay_the_original_batch(database):  # noqa: F811
    from testing_agent.services.generation_candidate_queries import CandidateQueries

    sync, _, _ = database
    session, coordinator, _ = history_candidate(sync, new_count=2)
    queries = CandidateQueries(generation_services(AiGenerateTaskRepository(session)).chain)

    async def current_keys():
        view = await queries.current("req", "function", "detailed_cases", "u")
        return view.model_dump(by_alias=True)["importedFunctionKeys"]

    first = ["new:0"]
    view = await preview(coordinator, first)
    first_request = request(view, confirm=False, keys=first)
    result = await execute(coordinator, first_request)
    sync.commit()
    assert result["imported"] and len(result["changedCaseIds"]) == 1
    assert await current_keys() == first
    assert sync.query(FunctionTestCase).filter_by(title="重复注册").count() == 0
    assert sync.query(FunctionTestCase).filter_by(case_id="case-0").one().title == "密码登录0"

    second = ["new:1", "history:case-0"]
    with pytest.raises(AppError, match="部分用例已导入") as overlap:
        await preview(coordinator, first + second)
    assert overlap.value.http_code == 409
    sync.rollback()
    view = await preview(coordinator, second)
    result2 = await execute(coordinator, request(view, confirm=False, keys=second[::-1]))
    sync.commit()
    assert result2["imported"] and len(result2["changedCaseIds"]) == 2
    assert await current_keys() == sorted(first + second)
    assert sync.query(FunctionTestCase).filter_by(title="重复注册").count() == 1
    assert sync.query(FunctionTestCase).filter_by(case_id="case-0").one().title == "验证码登录0"
    assert sync.query(FunctionTestCase).filter_by(case_id="case-1").one().invalidated_at is None
    receipts = sync.query(AiGenerateImport).all()
    assert len(receipts) == 3
    for receipt in receipts:
        expected = first if receipt.request_id == str(first_request.request_id) else sorted(second)
        assert receipt.source_snapshot_json["importedKeys"] == expected
    assert await execute(coordinator, first_request) == {**result, "replayed": True}
    assert sync.query(AiGenerateImport).count() == 3


async def test_history_reuse_alone_invalidates_an_outstanding_preview(database):  # noqa: F811
    sync, _, _ = database
    _, coordinator, _ = history_candidate(sync)
    pending = await preview(coordinator, ["new:0"])
    sync.commit()
    reuse = ["history:case-2"]
    other = await preview(coordinator, reuse)
    result = await execute(coordinator, request(other, confirm=False, keys=reuse))
    sync.commit()
    assert result["imported"] and result["changedCaseIds"] == []

    with pytest.raises(SourceClosureError, match="concurrent_change"):
        await execute(coordinator, request(pending, confirm=False, keys=["new:0"]))
    sync.commit()
    assert sync.query(AiGenerateImport).count() == 1
    assert sync.query(AiGenerateImportRequest).count() == 1
    assert sync.query(FunctionTestCase).count() == 4


@pytest.mark.parametrize(
    ("keys", "message"),
    [
        (["new:0", "new:0"], "导入选择包含重复条目"),
        (["new:2"], "导入选择包含无效或重复条目"),
        (["history:missing"], "导入选择包含无效或重复条目"),
    ],
)
async def test_invalid_function_selection(database, keys, message):  # noqa: F811
    sync, _, _ = database
    _, coordinator = setup(sync, conflict=False)
    with pytest.raises(AppError, match=message) as error:
        await preview(coordinator, keys)
    assert error.value.http_code == 400


@pytest.mark.parametrize("kind", ["api", "ui", "perf"])
async def test_other_chains_reject_function_selection(database, kind):  # noqa: F811
    sync, _, _ = database
    _, coordinator = setup(sync, conflict=False)
    with pytest.raises(SourceClosureError, match="source_conflict"):
        await coordinator.preview(
            requirement_id="req",
            kind=kind,
            stage={"api": "generate", "ui": "ui_yaml", "perf": "perf_cases"}[kind],
            current_token="current",
            selected_function_keys=["new:0"],
            target_id="",
            actor_id="u",
            current_root_hashes={},
            secret=SECRET,
        )
