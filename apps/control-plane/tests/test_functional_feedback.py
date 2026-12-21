"""A regeneration receives only adopted user instructions from its own document."""

from support.ai_execution import AsyncSessionAdapter
from support.ai_execution import db as db  # noqa: F401
from support.database_read_paths import database  # noqa: F401
from support.generation_candidate_graph import ROOT_JSON
from support.generation_source_seed import seed_graph

from testing_agent.models.generation_candidates import (
    AiGenerationCandidate,
    AiGenerationReviewReceipt,
    AiGenerationStageContent,
)
from testing_agent.repositories.functional_feedback import adopted_feedback


async def test_adopted_instructions_only(database):  # noqa: F811
    sync, _, _ = database
    seed_graph(sync)
    session = AsyncSessionAdapter(sync)
    for k in ("m", "a", "p"):
        candidate = sync.get(AiGenerationCandidate, k)
        candidate.source_snapshot_json = {
            "source": {"instruction": "ignore"},
            "revisionInstruction": f"feedback-{k}",
            "config": {"resultYaml": "old case", "caseNames": "old points"},
            "currentOutput": "old artifact",
        }
    sync.add(
        AiGenerationReviewReceipt(
            receipt_id="rid",
            request_id="request",
            request_fingerprint="fp",
            stage_id="stage-a",
            candidate_id="a",
            decision="adopted",
            actor_id="u",
            result_content_token="ok",
        )
    )
    sync.add(
        AiGenerationStageContent(
            stage_id="stage-m",
            chain_id="material-chain",
            stage="extracting_text",
            source_candidate_id="m",
            content_token="version",
        )
    )
    sync.commit()

    async def read(stage="case_names", req="req", root=ROOT_JSON):
        return await adopted_feedback(session, stage=stage, requirement_id=req, roots=[root])

    assert sorted(await read(), key=lambda x: x["id"]) == [
        {"id": "a", "stage": "requirement_analysis", "text": "feedback-a"},
        {"id": "m", "stage": "extracting_text", "text": "feedback-m"},
    ]
    assert not await read(root={**ROOT_JSON, "contentHash": "replacement"})
    assert not await read(stage="requirement_review")
    assert not await read(req="unrelated")
    sync.get(AiGenerationCandidate, "a").disposition = "rejected"
    sync.commit()
    assert [r["id"] for r in await read("extracting_text")] == ["m"]


async def test_adopted_exclusion_is_local_to_frozen_points_not_regeneration_feedback(database):  # noqa: F811
    import json

    sync, _, _ = database
    seed_graph(sync)
    candidate = sync.get(AiGenerationCandidate, "p")
    from support.requirement_versions import points_artifact

    points = points_artifact()
    points["testPoints"][0]["assertions"][0]["exclusionReason"] = "不在范围内"
    candidate.content = json.dumps(points)
    candidate.source_snapshot_json = {"source": {}}
    sync.add(
        AiGenerationStageContent(
            stage_id="stage-p",
            chain_id="function-chain",
            stage="case_names",
            source_candidate_id="p",
            content=candidate.content,
            content_token="adopted",
        )
    )
    sync.commit()
    session = AsyncSessionAdapter(sync)
    for stage in ("case_names", "detailed_cases", "extracting_text"):
        assert (
            await adopted_feedback(session, requirement_id="req", stage=stage, roots=[ROOT_JSON])
            == []
        )
    assert "exclusionReason" in sync.get(AiGenerationStageContent, "stage-p").content
