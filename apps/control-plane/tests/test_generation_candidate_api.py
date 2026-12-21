"""Candidate reads enforce requirement, stage and project access boundaries."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
import sqlalchemy as sa
from support.project_api import account, api, project  # noqa: F401

from testing_agent.domain.generation_chain import CANDIDATE_DELETED_REASON
from testing_agent.models.ai_generate_task import AiGenerateTask
from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
from testing_agent.models.ai_generation_stage import AiGenerationStage
from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    AiGenerationReviewReceipt,
    AiGenerationStageContent,
    RequirementGenerationChain,
)
from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint import Sprint
from testing_agent.repositories.generation_candidate_history import candidate_history_rows

SOURCE_MANIFEST = {
    "generationMode": "trial",
    "lineageHash": "lineage-a",
    "sources": [
        {
            "requirementId": "candidate-req",
            "chainKind": "function",
            "stage": "requirement_analysis",
            "sourceKind": "candidate",
            "candidateId": "upstream-a",
            "snapshotId": "upstream-snapshot-a",
            "contentHash": "content-hash-a",
            "basisHash": "basis-hash-a",
        }
    ],
    "rootSources": [],
    "selectedSources": [
        {
            "chainKind": "function",
            "stage": "requirement_analysis",
            "sourceKind": "candidate",
            "candidateId": "upstream-a",
            "snapshotId": "upstream-snapshot-a",
        }
    ],
}


def seed_candidates(client, project_id, user_id, *, with_derived=False, with_attempt=False):
    async def insert():
        async with client.app.state.test_sessions() as session:
            now = datetime.now(UTC)
            session.add(
                Sprint(
                    sprint_id="candidate-sprint",
                    project_id=project_id,
                    name="s",
                    start_time=now,
                    end_time=now + timedelta(days=1),
                )
            )
            await session.flush()
            session.add_all(
                [
                    Requirement(
                        requirement_id="candidate-req", sprint_id="candidate-sprint", name="r"
                    ),
                    Requirement(
                        requirement_id="candidate-other", sprint_id="candidate-sprint", name="other"
                    ),
                ]
            )
            await session.flush()
            session.add(
                AiGenerateTask(
                    task_id="candidate-task",
                    task_type="functional_case_generate",
                    name="task",
                    project_id=project_id,
                    sprint_id="candidate-sprint",
                    requirement_id="candidate-req",
                    creator_user_id=user_id,
                    source_type="requirement",
                    source_content="",
                )
            )
            await session.flush()
            session.add_all(
                [
                    RequirementGenerationChain(
                        chain_id="candidate-chain",
                        requirement_id="candidate-req",
                        kind="function",
                        task_id="candidate-task",
                    ),
                    AiGenerationStage(
                        id="candidate-stage", task_id="candidate-task", stage="case_names"
                    ),
                ]
            )
            await session.flush()
            if with_attempt:
                session.add(
                    AiGenerationAttempt(
                        id="candidate-attempt-b",
                        stage_id="candidate-stage",
                        attempt_no=1,
                        operation="generate",
                        status="success",
                        output_content="private-b",
                        output_format="text",
                        requested_by=user_id,
                        created_at=now,
                    )
                )
                await session.flush()
            for index, value in enumerate(("a", "b")):
                session.add(
                    AiGenerationCandidate(
                        candidate_id=value,
                        snapshot_id=f"snapshot-{value}",
                        chain_id="candidate-chain",
                        stage_id="candidate-stage",
                        origin_attempt_id="candidate-attempt-b"
                        if value == "b" and with_attempt
                        else None,
                        current_attempt_id="candidate-attempt-b"
                        if value == "b" and with_attempt
                        else None,
                        content=f"private-{value}",
                        format="text",
                        context_json={"formatInfo": "test"},
                        candidate_token=f"token-{value}",
                        disposition="available",
                        generation_mode="trial",
                        created_by=user_id,
                        source_snapshot_json={"secret": "private-input"},
                        source_manifest_json=SOURCE_MANIFEST if value == "a" else None,
                        created_at=now + timedelta(seconds=index),
                    )
                )
            if with_derived:
                session.add(
                    AiGenerationCandidate(
                        candidate_id="c",
                        snapshot_id="snapshot-c",
                        chain_id="candidate-chain",
                        stage_id="candidate-stage",
                        derived_from_candidate_id="b",
                        content="private-c",
                        format="text",
                        candidate_token="token-c",
                        disposition="available",
                        generation_mode="trial",
                        created_by=user_id,
                        created_at=now + timedelta(seconds=2),
                    )
                )
            await session.flush()
            session.add(
                AiGenerationStageContent(
                    stage_id="candidate-stage",
                    chain_id="candidate-chain",
                    stage="case_names",
                    content="private-a",
                    content_token="slot-token",
                    source_candidate_id="a",
                    source_manifest_json=SOURCE_MANIFEST,
                )
            )
            await session.commit()

    asyncio.run(insert())


def test_candidate_listing_and_detail_are_scoped_and_bounded(api):  # noqa: F811
    user, owner = account(api, "candidate-owner")
    pid = project(api, owner)
    _, viewer = account(api, "candidate-viewer")
    _, outsider = account(api, "candidate-outsider")
    assert (
        api.post(
            f"/v1/projects/{pid}/members",
            headers=owner,
            json={"name": "candidate-viewer", "role": "viewer"},
        ).status_code
        == 200
    )
    seed_candidates(api, pid, user["userId"])
    base = "/v1/requirements/candidate-req/generation/function/stages/case_names/candidates"

    response = api.get(base + "?page=1&pageSize=1", headers=viewer)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["total"] == 2 and data["items"][0]["candidateId"] == "b"
    assert "private-b" not in response.text and "private-input" not in response.text
    response = api.get(base + "?page=2&pageSize=1", headers=owner)
    assert response.json()["data"]["items"][0]["isCurrent"] is True
    detail = api.get(base + "/a", headers=viewer)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["content"] == "private-a"
    assert detail.json()["data"]["sourceTrace"] == [
        {
            "chainKind": "function",
            "stage": "requirement_analysis",
            "sourceKind": "candidate",
            "candidateId": "upstream-a",
            "snapshotId": "upstream-snapshot-a",
        }
    ]
    current = api.get(
        "/v1/requirements/candidate-req/generation/function/stages/case_names/current",
        headers=owner,
    )
    assert current.status_code == 200, current.text
    assert current.json()["data"]["sourceTrace"] == detail.json()["data"]["sourceTrace"]
    assert "private-input" not in detail.text
    assert "contextJson" not in detail.text
    assert api.get(base, headers=outsider).status_code == 403
    assert api.get(base + "/a", headers=outsider).status_code == 403
    assert api.get(base + "?pageSize=101", headers=owner).status_code == 400
    assert (
        api.get(base.replace("candidate-req", "candidate-other") + "/a", headers=owner).status_code
        == 404
    )
    assert (
        api.get(base.replace("case_names", "detailed_cases") + "/a", headers=owner).status_code
        == 404
    )


def test_candidate_rejection_is_scoped_idempotent_and_preserves_current(api):  # noqa: F811
    user, owner = account(api, "candidate-writer")
    pid = project(api, owner)
    _, viewer = account(api, "candidate-reader")
    assert (
        api.post(
            f"/v1/projects/{pid}/members",
            headers=owner,
            json={"name": "candidate-reader", "role": "viewer"},
        ).status_code
        == 200
    )
    seed_candidates(api, pid, user["userId"])
    base = "/v1/requirements/candidate-req/generation/function/stages/case_names/candidates"
    request_id = str(uuid4())
    body = {
        "action": "reject",
        "expectedCandidateToken": "token-b",
        "requestId": request_id,
        "comment": "不采用",
    }
    assert api.post(base + "/b/disposition", headers=viewer, json=body).status_code == 403
    assert (
        api.post(
            base + "/a/disposition",
            headers=owner,
            json={
                "action": "reject",
                "expectedCandidateToken": "token-a",
                "requestId": str(uuid4()),
            },
        ).status_code
        == 400
    )
    first = api.post(base + "/b/disposition", headers=owner, json=body)
    assert first.status_code == 200, first.text
    result = first.json()["data"]
    assert result["candidateId"] == "b" and result["disposition"] == "rejected"
    assert result["candidateToken"] != "token-b"
    replay = api.post(base + "/b/disposition", headers=owner, json=body)
    assert replay.status_code == 200 and replay.json()["data"] == result
    assert (
        api.post(
            base + "/b/disposition", headers=owner, json={**body, "action": "delete"}
        ).status_code
        == 400
    )
    listing = api.get(base, headers=owner).json()["data"]["items"]
    rows = {item["candidateId"]: item for item in listing}
    assert rows["a"]["isCurrent"] and rows["a"]["disposition"] == "available"
    assert not rows["b"]["isCurrent"] and rows["b"]["disposition"] == "rejected"

    async def receipts():
        from sqlalchemy import select

        async with api.app.state.test_sessions() as session:
            return list((await session.scalars(select(AiGenerationReviewReceipt))).all())

    saved = asyncio.run(receipts())
    assert len(saved) == 1 and saved[0].comment == "不采用"
    assert saved[0].result_candidate_token == result["candidateToken"]


@pytest.mark.parametrize("reject_first", [False, True], ids=["available", "rejected"])
def test_candidate_deletion_removes_row_and_keeps_derived_candidates(api, reject_first):  # noqa: F811
    user, owner = account(api, "candidate-deleter")
    pid = project(api, owner)
    _, viewer = account(api, "candidate-delete-reader")
    assert (
        api.post(
            f"/v1/projects/{pid}/members",
            headers=owner,
            json={"name": "candidate-delete-reader", "role": "viewer"},
        ).status_code
        == 200
    )
    seed_candidates(api, pid, user["userId"], with_derived=True, with_attempt=True)
    base = "/v1/requirements/candidate-req/generation/function/stages/case_names/candidates"
    body = {
        "action": "delete",
        "expectedCandidateToken": "token-b",
        "requestId": str(uuid4()),
        "comment": "删除",
    }
    if reject_first:
        rejection = api.post(
            base + "/b/disposition",
            headers=owner,
            json={
                "action": "reject",
                "expectedCandidateToken": "token-b",
                "requestId": str(uuid4()),
            },
        )
        assert rejection.status_code == 200, rejection.text
        assert api.post(base + "/b/disposition", headers=owner, json=body).status_code == 400
        body["expectedCandidateToken"] = rejection.json()["data"]["candidateToken"]
    assert api.post(base + "/b/disposition", headers=viewer, json=body).status_code == 403
    assert (
        api.post(
            base + "/a/disposition",
            headers=owner,
            json={
                **body,
                "expectedCandidateToken": "token-a",
                "requestId": str(uuid4()),
            },
        ).status_code
        == 400
    )
    first = api.post(base + "/b/disposition", headers=owner, json=body)
    assert first.status_code == 200, first.text
    result = first.json()["data"]
    assert result["candidateId"] == "b" and result["disposition"] == "deleted"
    assert result["candidateToken"] is None
    replay = api.post(base + "/b/disposition", headers=owner, json=body)
    assert replay.status_code == 200 and replay.json()["data"] == result
    listing = api.get(base, headers=owner).json()["data"]
    assert listing["total"] == 2
    assert {item["candidateId"] for item in listing["items"]} == {"a", "c"}
    assert api.get(base + "/b", headers=owner).status_code == 404
    current = api.get(
        "/v1/requirements/candidate-req/generation/function/stages/case_names/current",
        headers=owner,
    )
    assert current.json()["data"]["content"] == "private-a"

    async def inspect():
        async with api.app.state.test_sessions() as session:
            deleted = await session.scalar(
                sa.select(AiGenerationCandidate).where(AiGenerationCandidate.candidate_id == "b")
            )
            derived = await session.scalar(
                sa.select(AiGenerationCandidate).where(AiGenerationCandidate.candidate_id == "c")
            )
            attempt = await session.scalar(
                sa.select(AiGenerationAttempt).where(
                    AiGenerationAttempt.id == "candidate-attempt-b"
                )
            )
            receipts = list(
                (
                    await session.scalars(
                        sa.select(AiGenerationReviewReceipt).where(
                            AiGenerationReviewReceipt.candidate_id == "b"
                        )
                    )
                ).all()
            )
            rows, _counts, pending, _latest, _imports = await candidate_history_rows(
                session, "candidate-task", 1, 20, "all"
            )
            return deleted, derived, attempt, receipts, rows, _counts, pending

    deleted, derived, attempt, receipts, rows, _counts, pending = asyncio.run(inspect())
    assert deleted is None
    assert derived is not None and derived.derived_from_candidate_id is None
    assert attempt is not None and attempt.invalidated_reason == CANDIDATE_DELETED_REASON
    by_decision = {receipt.decision: receipt for receipt in receipts}
    assert len(receipts) == (2 if reject_first else 1)
    if reject_first:
        assert by_decision["rejected"].result_candidate_token == body["expectedCandidateToken"]
    assert by_decision["deleted"].result_candidate_token is None
    assert rows[0].invalidated_reason == CANDIDATE_DELETED_REASON
    assert pending == 0


def test_edit_unreferenced_candidate_validates_and_never_replaces_current(api):  # noqa: F811
    user, owner = account(api, "candidate-editor")
    pid = project(api, owner)
    _, viewer = account(api, "candidate-edit-reader")
    assert (
        api.post(
            f"/v1/projects/{pid}/members",
            headers=owner,
            json={"name": "candidate-edit-reader", "role": "viewer"},
        ).status_code
        == 200
    )
    seed_candidates(api, pid, user["userId"])

    async def prepare():
        async with api.app.state.test_sessions() as session:
            task = await session.scalar(
                sa.select(AiGenerateTask).where(AiGenerateTask.task_id == "candidate-task")
            )
            chain = await session.get(RequirementGenerationChain, "candidate-chain")
            stage = await session.get(AiGenerationStage, "candidate-stage")
            candidates = list((await session.scalars(sa.select(AiGenerationCandidate))).all())
            assert task and chain and stage
            task.task_type = "api_case_generate"
            chain.kind = "api"
            stage.stage = "interface_extract"
            slot = await session.get(AiGenerationStageContent, "candidate-stage")
            assert slot
            slot.stage = "interface_extract"
            session.add(
                AiGenerationAttempt(
                    id="edit-input",
                    stage_id="candidate-stage",
                    attempt_no=1,
                    operation="generate",
                    requested_by=user["userId"],
                    status="success",
                    output_content='{"interfaces": {}}',
                    output_format="json",
                    invalidated_reason="",
                )
            )
            for candidate in candidates:
                candidate.current_attempt_id = "edit-input"
                candidate.content = '{"interfaces": {}}'
                candidate.format = "json"
                candidate.source_snapshot_json = {"source": {}}
                candidate.context_json = {"moduleGeneration": {"sequence": 1}, "source": "keep"}
            await session.commit()

    asyncio.run(prepare())
    base = "/v1/requirements/candidate-req/generation/api/stages/interface_extract/candidates"
    body = {
        "expectedCandidateToken": "token-b",
        "expectedAttemptId": "edit-input",
        "content": '{"interfaces": {"login": {}}}',
    }
    assert api.put(base + "/b", headers=viewer, json=body).status_code == 403
    assert (
        api.put(
            base + "/a", headers=owner, json={**body, "expectedCandidateToken": "token-a"}
        ).status_code
        == 400
    )
    assert (
        api.put(base + "/b", headers=owner, json={**body, "content": "invalid json"}).status_code
        == 400
    )
    assert (
        api.put(
            base + "/b",
            headers=owner,
            json={**body, "content": '{"interfaces": {}, "interfaces": {"other": {}}}'},
        ).status_code
        == 400
    )
    response = api.put(base + "/b", headers=owner, json=body)
    assert response.status_code == 200, response.text
    edited = response.json()["data"]
    assert edited["candidateToken"] != "token-b" and edited["snapshotId"] != "snapshot-b"
    assert edited["currentAttemptId"] != "edit-input" and "login" in edited["content"]

    async def edited_attempt():
        async with api.app.state.test_sessions() as session:
            return await session.get(AiGenerationAttempt, edited["currentAttemptId"])

    attempt = asyncio.run(edited_attempt())
    assert attempt.operation == "edit" and attempt.execution_id is None
    assert not attempt.worker_task_id
    assert attempt.output_context_json == {"source": "keep"}
    assert api.put(base + "/b", headers=owner, json=body).status_code == 400
    listing = api.get(base, headers=owner).json()["data"]["items"]
    rows = {item["candidateId"]: item for item in listing}
    assert rows["a"]["isCurrent"] and not rows["b"]["isCurrent"]
    derive_body = {
        "expectedCandidateToken": "token-a",
        "expectedAttemptId": "edit-input",
        "content": '{"interfaces": {"derived": {}}}',
        "requestId": str(uuid4()),
    }
    assert api.post(base + "/a/derive", headers=viewer, json=derive_body).status_code == 403
    assert (
        api.post(
            base + "/a/derive", headers=owner, json={**derive_body, "content": "invalid"}
        ).status_code
        == 400
    )
    response = api.post(base + "/a/derive", headers=owner, json=derive_body)
    assert response.status_code == 200, response.text
    result = response.json()["data"]
    derived_id = result["candidateId"]
    assert derived_id not in {"a", "b"}
    detail = api.get(base + "/" + derived_id, headers=owner).json()["data"]
    assert detail["derivedFromCandidateId"] == "a" and not detail["isCurrent"]
    assert "derived" in detail["content"]
    assert (
        api.put(
            base + "/" + derived_id,
            headers=owner,
            json={
                "expectedCandidateToken": result["candidateToken"],
                "expectedAttemptId": detail["currentAttemptId"],
                "content": '{"interfaces": {"newer": {}}}',
            },
        ).status_code
        == 200
    )
    replay = api.post(base + "/a/derive", headers=owner, json=derive_body)
    assert replay.status_code == 200 and replay.json()["data"] == result
    newer = api.get(base + "/" + derived_id, headers=owner).json()["data"]
    assert "newer" in newer["content"] and newer["candidateToken"] != result["candidateToken"]
    current = api.get(base + "/a", headers=owner).json()["data"]
    assert current["isCurrent"] and current["frozenAt"] is not None


@pytest.mark.parametrize(
    "relation", ["downstream", "revision_parent", "pending", "claimed", "running"]
)
def test_protect_referenced_candidate_after_switch(api, relation):  # noqa: F811
    user, owner = account(api, "candidate-reference")
    seed_candidates(api, project(api, owner), user["userId"], with_derived=True, with_attempt=True)
    base = "/v1/requirements/candidate-req/generation/function/stages/case_names/candidates"
    assert (
        api.get(base + "/a", headers=owner).json()["data"]["blockingReferences"][0]["relation"]
        == "current"
    )

    async def switch():
        async with api.app.state.test_sessions() as session:
            slot = await session.get(AiGenerationStageContent, "candidate-stage")
            slot.source_candidate_id = "b"
            old = await session.get(AiGenerationCandidate, "a")
            old.frozen_at = datetime.now(UTC)
            child = await session.get(AiGenerationCandidate, "c")
            parent = {"revisionParent": {"candidateId": "a"}}
            if relation == "downstream":
                session.add(
                    AiGenerationStage(
                        id="next-stage", task_id="candidate-task", stage="detailed_cases"
                    )
                )
                await session.flush()
                session.add(
                    AiGenerationStageContent(
                        stage_id="next-stage",
                        chain_id="candidate-chain",
                        stage="detailed_cases",
                        content_token="next-token",
                    )
                )
                child.stage_id = "next-stage"
                child.source_manifest_json = {"sources": [{"candidateId": "a"}]}
            elif relation == "revision_parent":
                child.source_snapshot_json = {"candidateProtocol": "single-current/2", **parent}
            else:
                attempt = await session.get(AiGenerationAttempt, "candidate-attempt-b")
                attempt.status = relation
                attempt.input_snapshot_json = (
                    parent
                    if relation == "running"
                    else {"candidateInput": {"selectedSources": [{"candidateId": "a"}]}}
                )
            await session.commit()

    asyncio.run(switch())
    refs = api.get(base + "/a", headers=owner).json()["data"]["blockingReferences"]
    active = relation in ("pending", "claimed", "running")
    assert [ref["relation"] for ref in refs] == ["active_attempt" if active else relation]
    affected_stage = "detailed_cases" if relation == "downstream" else "case_names"
    assert refs[0]["stage"] == affected_stage
    assert refs[0]["attemptId" if active else "candidateId"] == (
        "candidate-attempt-b" if active else "c"
    )

    def dispose(target, action):
        url = base.replace("case_names", affected_stage) if target == "c" else base
        return api.post(
            f"{url}/{target}/disposition",
            headers=owner,
            json={
                "action": action,
                "expectedCandidateToken": f"token-{target}",
                "requestId": str(uuid4()),
            },
        )

    for action in ("reject", "delete"):
        blocked = dispose("a", action)
        assert blocked.status_code == 400 and affected_stage in blocked.text
    if active:

        async def finish():
            async with api.app.state.test_sessions() as session:
                attempt = await session.get(AiGenerationAttempt, "candidate-attempt-b")
                attempt.status = "canceled"
                await session.commit()

        asyncio.run(finish())
    else:
        assert dispose("c", "delete").status_code == 200
    assert api.get(base + "/a", headers=owner).json()["data"]["blockingReferences"] == []
    assert dispose("a", "delete").status_code == 200


def test_point_edit_compares_saved_candidate_even_when_form_drops_reviews(api):  # noqa: F811
    import json

    user, owner = account(api, "point-editor")
    seed_candidates(api, project(api, owner), user["userId"], with_attempt=True)
    refs = dict(
        materialBlockIds=["B1"],
        testObjectIds=[],
        impactAreaIds=[],
        riskIds=[],
        materialQuestionIds=[],
        scopeQuestionIds=[],
    )
    point = dict(
        id="P1",
        module="登录",
        name="【登录】验证提交",
        dimension="功能场景",
        basis="direct",
        confirmedCriteria=dict(expectedResult="成功"),
        **refs,
    )
    issue = dict(
        kind="missing",
        targetType="missing",
        targetId=None,
        issue="缺少场景",
        suggestion="补充",
        **refs,
    )
    goal = dict(
        id="G1",
        context="访客",
        action="提交",
        expected="成功",
        pointIds=["P1"],
        materialBlockIds=["B1"],
    )
    saved = dict(
        schemaVersion="1.0",
        artifactType="traceable_test_points",
        testPoints=[point],
        coverageGaps=[],
        acceptanceCriteria=[goal],
        reviewIssues=[issue],
        reviewStatus="independent_review_failed",
    )

    async def prepare():
        async with api.app.state.test_sessions() as session:
            row = await session.get(AiGenerationCandidate, "b")
            row.content = json.dumps(saved)
            row.format = "json"
            row.source_snapshot_json = {
                "source": {"sourceContent": {"materialBlocks": [{"id": "B1"}]}},
                "config": {"requirementAnalysis": {}},
            }
            await session.commit()

    asyncio.run(prepare())

    def update(value):
        return api.put(
            "/v1/requirements/candidate-req/generation/function/stages/case_names/candidates/b",
            headers=owner,
            json=dict(
                expectedCandidateToken="token-b",
                expectedAttemptId="candidate-attempt-b",
                content=json.dumps(value),
            ),
        )

    assert update(dict(saved, acceptanceCriteria=[])).status_code == 400
    assert update(dict(saved, testPoints=[], acceptanceCriteria=[])).status_code == 400
    response = update(
        dict(saved, testPoints=[dict(point, name="【登录】验证取消")], reviewIssues=[])
    )
    assert response.status_code == 200, response.text
    result = json.loads(response.json()["data"]["content"])
    assert result["reviewIssues"] == [issue]
    assert result["acceptanceCriteria"][0]["needsReview"]
    assert "confirmedCriteria" not in result["testPoints"][0]


def test_current_reports_upstream_switch_and_clear_without_mutation(api):  # noqa: F811
    user, owner = account(api, "drift-reader")
    seed_candidates(api, project(api, owner), user["userId"])
    url = "/v1/requirements/candidate-req/generation/function/stages/case_names/current"

    async def change(key):
        async with api.app.state.test_sessions() as session:
            if key == "upstream-a":
                session.add(
                    AiGenerationStage(
                        id="up", task_id="candidate-task", stage="requirement_analysis"
                    )
                )
                await session.flush()
                for suffix in ("a", "b"):
                    session.add(
                        AiGenerationCandidate(
                            candidate_id="upstream-" + suffix,
                            snapshot_id="upstream-snapshot-" + suffix,
                            stage_id="up",
                            chain_id="candidate-chain",
                            content="up",
                            format="text",
                            candidate_token="up-" + suffix,
                            disposition="available",
                            generation_mode="current",
                            created_by=user["userId"],
                        )
                    )
                await session.flush()
                session.add(
                    AiGenerationStageContent(
                        stage_id="up",
                        chain_id="candidate-chain",
                        stage="requirement_analysis",
                        source_candidate_id=key,
                        content_token="up-slot",
                    )
                )
            else:
                slot = await session.get(AiGenerationStageContent, "up")
                slot.source_candidate_id = key
            await session.commit()

    for key, status in (("upstream-a", None), ("upstream-b", "outdated"), (None, "cleared")):
        asyncio.run(change(key))
        data = api.get(url, headers=owner).json()["data"]
        assert data["content"] == "private-a" and data["currentToken"] == "slot-token"
        assert not data["invalidatedAt"]
        assert data["upstreamDrift"] == (
            [
                dict(
                    chainKind="function",
                    stage="requirement_analysis",
                    usedCandidateId="upstream-a",
                    usedSnapshotId="upstream-snapshot-a",
                    currentCandidateId=key,
                    currentSnapshotId="upstream-snapshot-b" if key else None,
                    status=status,
                )
            ]
            if status
            else []
        )
