"""Read-only material hints and pending items for the final candidate."""

from testing_agent_ai_worker.tasks.runtime_json import ModelContractError
from testing_agent_ai_worker.traceable_test_points import (
    TraceableTestPointsError,
    pending_blocks,
    validate_executable_sources,
)


def generation_material(material: dict) -> dict:
    pending = pending_blocks(material)
    return {**material, "unconfirmedBlockIds": sorted(pending)} if pending else material


def attach_pending(content: dict, material: dict, original: dict) -> None:
    pending = pending_blocks(material)
    if not pending:
        return
    deferred = {r["pointId"] for r in content.get("pendingTestPoints", [])}
    try:
        validate_executable_sources(
            [p for p in original["testPoints"] if p["id"] not in deferred],
            [
                r
                for r in content.get("acceptanceEvidence", [])
                if r["status"] not in {"pending", "excluded"}
            ],
            material,
        )
    except TraceableTestPointsError as exc:
        raise ModelContractError(str(exc)) from exc
    for block in sorted(pending):
        texts = list(
            dict.fromkeys(
                item["text"]
                for function in material["functions"]
                for section in function["sections"]
                for item in section["items"]
                if item.get("status") == "unconfirmed" and block in item["materialBlockIds"]
            )
        )
        content.setdefault("pendingConfirmations", []).append(dict(blockId=block, items=texts))
