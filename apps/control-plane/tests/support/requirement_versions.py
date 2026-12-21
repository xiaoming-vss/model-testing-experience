"""Adopted requirement-understanding inputs for generation scenarios."""

import asyncio
import json
from pathlib import Path

from sqlalchemy import select

from testing_agent.schemas.generation_candidates import SourceSelection

ARTIFACT_FIXTURES = Path(__file__).resolve().parent.parent / "fixtures/requirement_artifacts"


def material_artifact() -> dict:
    fixture = ARTIFACT_FIXTURES / "readable-material.example.json"
    return json.loads(fixture.read_text())


def scope_artifact(description: str = "保存后展示结果") -> dict:
    return {
        "schemaVersion": "2.0",
        "artifactType": "test_scope_impact_risk",
        "nonTestableBlocks": [],
        "testObjects": [
            {
                "id": "TO1",
                "sourceBlockIds": ["B1"],
                "basisStatus": "confirmed",
                "entries": ["保存"],
                "exclusions": [],
                "name": "保存结果",
                "type": "数据",
                "description": description,
            }
        ],
        "impactAreas": [],
        "risks": [],
        "openQuestions": [],
    }


def points_artifact() -> dict:
    return {
        "schemaVersion": "2.0",
        "artifactType": "traceable_test_points",
        "reviewStatus": "self_review_only",
        "testPoints": [
            {
                "id": "tp-1",
                "module": "保存",
                "dimension": "功能场景",
                "title": "保存后展示结果",
                "entry": "保存",
                "precondition": "已填写",
                "assertions": [dict(id="tp-1.a1", check="展示结果", materialBlockIds=["B1"])],
                "basis": "direct",
                "materialBlockIds": ["B1"],
                "testObjectIds": ["TO1"],
                "impactAreaIds": [],
                "riskIds": [],
                "materialQuestionIds": [],
                "scopeQuestionIds": [],
            }
        ],
    }


def adopt_material(
    client,
    requirement_id,
    *,
    headers,
    project_id=None,
    sprint_id=None,
    content=None,
):
    """Create and adopt material through the candidate workflow for API tests."""
    from uuid import uuid4

    from support.project_api import seed_llm_connection, seed_requirement_source
    from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
    from testing_agent.models.requirement import Requirement
    from testing_agent.models.sprint import Sprint
    from testing_agent.models.worker_task import WorkerTask
    from testing_agent.services.stage_storage.worker import StageWorkerTransitions

    artifact = (
        content if content is not None else json.dumps(material_artifact(), ensure_ascii=False)
    )

    async def find_project():
        async with client.app.state.test_sessions() as session:
            requirement = await session.scalar(
                select(Requirement).where(Requirement.requirement_id == requirement_id)
            )
            sprint = await session.scalar(
                select(Sprint).where(Sprint.sprint_id == (sprint_id or requirement.sprint_id))
            )
            return project_id or sprint.project_id

    project = asyncio.run(find_project())
    seed_requirement_source(client, requirement_id)
    connection_id = seed_llm_connection(
        client,
        headers,
        project_id=project,
        name=f"material-{uuid4()}",
        base_url="https://llm.example",
        api_key="test",
        model_id="test",
    )
    base = (
        f"/v1/requirements/{requirement_id}/generation/requirement_analysis/stages/extracting_text"
    )
    launched = client.post(
        base + "/candidate-run",
        headers=headers,
        json={"connectionId": connection_id},
    )
    assert launched.status_code == 200, launched.text
    run = launched.json()["data"]

    async def finish():
        async with client.app.state.test_sessions() as session:
            attempt = await session.get(AiGenerationAttempt, run["attemptId"])
            await StageWorkerTransitions(session).completed(
                attempt.stage_id,
                attempt.id,
                run["requestId"],
                content=artifact,
                output_format="json",
                output_context=None,
            )
            queue = await session.scalar(
                select(WorkerTask).where(WorkerTask.task_id == run["requestId"])
            )
            queue.status = "success"
            await session.commit()

    asyncio.run(finish())
    candidates = client.get(base + "/candidates", headers=headers).json()["data"]["items"]
    candidate = next(item for item in candidates if item["currentAttemptId"] == run["attemptId"])
    current = client.get(base + "/current", headers=headers).json()["data"]
    adopted = client.post(
        base + "/adoption",
        headers=headers,
        json={
            "action": "adopt",
            "candidateId": candidate["candidateId"],
            "expectedCandidateToken": candidate["candidateToken"],
            "expectedAttemptId": run["attemptId"],
            "expectedCurrentToken": current["currentToken"],
            "requestId": str(uuid4()),
        },
    )
    assert adopted.status_code == 200, adopted.text
    return candidate["candidateId"]


def candidate_selection(candidate, kind: str, stage: str) -> SourceSelection:
    """Select a candidate as the source of a stage run."""
    return SourceSelection(
        chain_kind=kind,
        stage=stage,
        source_kind="candidate",
        candidate_id=candidate.candidate_id,
        snapshot_id=candidate.snapshot_id,
        expected_candidate_token=candidate.candidate_token,
    )


def frozen_point(*rows):
    return dict(
        id=rows[0]["pointId"],
        assertions=[
            dict(
                id=r["assertionId"],
                **{k: v for k, v in r.items() if k not in {"pointId", "assertionId"}},
            )
            for r in rows
        ],
    )


def detailed_cases(case_id="graph-case"):
    return json.dumps(
        dict(
            cases=[
                dict(
                    case_id=case_id,
                    case_title="example",
                    case_module="保存",
                    sourcePoints=[dict(stage="case_names", pointId="tp-1")],
                    test_steps=["保存"],
                    expected_results=["展示结果"],
                )
            ],
            assertionEvidence=[
                dict(
                    assertionId="tp-1.a1",
                    pointId="tp-1",
                    check="展示结果",
                    materialBlockIds=["B1"],
                    status="mapped",
                    evidence=[dict(caseId=case_id, step=1, action="保存", expected="展示结果")],
                )
            ],
        )
    )
