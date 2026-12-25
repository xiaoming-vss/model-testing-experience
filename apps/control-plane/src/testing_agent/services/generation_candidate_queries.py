"""Authorized, requirement-scoped candidate reads for the new storage model."""

from dataclasses import asdict

from testing_agent.core.errors import ErrBadRequest, ErrNotFound, dynamic_error
from testing_agent.domain.generation_chain import (
    HISTORICAL_REQUIREMENT_STAGE,
    HISTORICAL_STAGES,
    HISTORICAL_TEST_STAGE,
)
from testing_agent.models.generation_candidates import AiGenerationCandidate
from testing_agent.repositories.api_interface_match import read_extraction_attempt
from testing_agent.repositories.function_history_changes import imported_function_keys
from testing_agent.repositories.generation_candidate_storage import (
    candidate_stage_scope,
    current_source_candidate_id,
    current_source_versions,
    find_candidate_blocking_references,
    get_stage_candidate,
    list_candidate_summaries,
    read_current_stage,
)
from testing_agent.repositories.generation_import_receipts import read_api_import_record
from testing_agent.repositories.generation_schema import candidate_schema_installed
from testing_agent.schemas.api_interface_match import MatchExtractionAttemptView
from testing_agent.schemas.generation_candidates import (
    CandidateBasisSourceView,
    CandidateDetailView,
    CandidateListView,
    CandidateSourceTraceView,
    CandidateSummaryView,
    CurrentImportRecordView,
    CurrentStageView,
    UpstreamDriftView,
)
from testing_agent.schemas.generation_chain import ChainSourceInputsView
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.agent_review_view import browser_check
from testing_agent.services.generation_chain import GenerationChainService
from testing_agent.services.ui_generation_sources import ui_source_inputs


def _ui_source(kind: str, snapshot: object) -> ChainSourceInputsView | None:
    if kind != "ui" or not isinstance(snapshot, dict):
        return None
    source = snapshot.get("source")
    projected = ui_source_inputs(source) if isinstance(source, dict) else None
    return ChainSourceInputsView.model_validate(projected) if projected else None


# Frozen inputs that Studio reads to resolve item text: functional results carry
# the frozen material extraction, historical relations carry the frozen relation
# input (current and historical items), and historical verification carries the
# frozen run input (rule text and full cases). Other stage inputs stay internal.
_MATERIAL_STAGES = {
    "function": frozenset({"requirement_analysis", "case_names"}),
    "requirement_analysis": frozenset({HISTORICAL_REQUIREMENT_STAGE, HISTORICAL_TEST_STAGE}),
}


def _material_content(kind: str, stage: str, snapshot: object) -> str | None:
    """Expose only the frozen material of the stages listed in ``_MATERIAL_STAGES``."""
    if (kind, stage) == ("ui", "ui_surface") and isinstance(snapshot, dict):
        import json

        value = (snapshot.get("source") or {}).get("uiSurfaceMaterial")
        if not isinstance(value, dict) or value.get("content") is None:
            return None
        return json.dumps(value["content"], ensure_ascii=False)
    if stage not in _MATERIAL_STAGES.get(kind, frozenset()):
        return None
    source = snapshot.get("source") if isinstance(snapshot, dict) else None
    content = source.get("sourceContent") if isinstance(source, dict) else None
    return content if isinstance(content, str) and content else None


def _source_trace(manifest: object) -> list[CandidateSourceTraceView]:
    """Return upstream stage selections without exposing the full source closure."""
    if not isinstance(manifest, dict):
        return []
    selected = manifest.get("selected_sources", manifest.get("selectedSources"))
    if not isinstance(selected, list):
        return []
    trace: list[CandidateSourceTraceView] = []
    for item in selected:
        if not isinstance(item, dict):
            continue
        try:
            trace.append(CandidateSourceTraceView.model_validate(item))
        except ValueError:
            continue
    return trace


def basis_sources(manifest: object) -> list[CandidateBasisSourceView]:
    """Return the frozen stage snapshots this content was generated from."""
    if not isinstance(manifest, dict):
        return []
    sources = manifest.get("sources")
    if not isinstance(sources, list):
        return []
    selected = manifest.get("selected_sources", manifest.get("selectedSources"))
    direct_keys = (
        {
            (item.get("chain_kind", item.get("chainKind")), item.get("stage"))
            for item in selected
            if isinstance(item, dict)
        }
        if isinstance(selected, list)
        else set()
    )
    basis: list[CandidateBasisSourceView] = []
    for item in sources:
        if not isinstance(item, dict):
            continue
        chain_kind = item.get("chain_kind", item.get("chainKind"))
        stage = item.get("stage")
        candidate_id = item.get("candidate_id", item.get("candidateId"))
        snapshot_id = item.get("snapshot_id", item.get("snapshotId"))
        if not all(
            isinstance(value, str) and value
            for value in (chain_kind, stage, candidate_id, snapshot_id)
        ):
            continue
        try:
            basis.append(
                CandidateBasisSourceView.model_validate(
                    {
                        "chain_kind": chain_kind,
                        "stage": stage,
                        "source_kind": item.get("source_kind", item.get("sourceKind")),
                        "candidate_id": candidate_id,
                        "snapshot_id": snapshot_id,
                        "direct": (chain_kind, stage) in direct_keys,
                    }
                )
            )
        except ValueError:
            continue
    return basis


class CandidateQueries:
    def __init__(self, chain: GenerationChainService) -> None:
        self.chain = chain
        self.session = chain.tasks.session

    async def scope(
        self, requirement_id: str, kind: DesignKind, stage: str, user_id: str
    ) -> tuple[str, str] | None:
        await self.chain.scope(requirement_id, user_id)
        self.chain.validate_stage(kind, stage)
        if not await candidate_schema_installed(self.session):
            raise dynamic_error(ErrBadRequest, "候选数据表尚未安装，请先完成数据库升级")
        row = await candidate_stage_scope(
            self.session, requirement_id=requirement_id, kind=kind, stage=stage
        )
        if row is None:
            return None
        await self.chain.access.validate_task_scope(row[2])
        return row[0], row[1]

    async def list(
        self,
        requirement_id: str,
        kind: DesignKind,
        stage: str,
        user_id: str,
        page: int,
        page_size: int,
    ) -> CandidateListView:
        scope = await self.scope(requirement_id, kind, stage, user_id)
        if scope is None:
            return CandidateListView(items=[], total=0, page=page, page_size=page_size)
        rows, total = await list_candidate_summaries(
            self.session, chain_id=scope[0], stage_id=scope[1], page=page, page_size=page_size
        )
        return CandidateListView(
            items=[CandidateSummaryView.model_validate(asdict(row)) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
        )

    async def extraction_attempt(
        self, requirement_id: str, attempt_id: str, user_id: str
    ) -> MatchExtractionAttemptView:
        scope = await self.scope(requirement_id, "api", "interface_extract", user_id)
        if scope is None:
            raise ErrNotFound()
        view = await read_extraction_attempt(
            self.session,
            requirement_id=requirement_id,
            chain_id=scope[0],
            stage_id=scope[1],
            attempt_id=attempt_id,
        )
        if view is None:
            raise ErrNotFound()
        return MatchExtractionAttemptView.model_validate(view)

    async def api_import_record(
        self, requirement_id: str, import_id: str, user_id: str
    ) -> CurrentImportRecordView:
        scope = await self.scope(requirement_id, "api", "generate", user_id)
        if scope is None:
            raise ErrNotFound()
        view = await read_api_import_record(
            self.session, requirement_id=requirement_id, chain_id=scope[0], import_id=import_id
        )
        if view is None:
            raise ErrNotFound()
        return CurrentImportRecordView.model_validate(view)

    async def _perf_review(self, stage, chain_id, user_id, snapshot, content, context):
        if stage not in {"perf_scenarios", "perf_plans", "perf_cases"} or not content:
            return None
        import json

        from testing_agent.domain.perf_review import review
        from testing_agent.repositories.api_environment_var import performance_variable_keys

        src = ((snapshot or {}).get("config") or {}).get("perfInput")
        if not src or not src.get("interfaces"):
            return None
        envs = (
            await performance_variable_keys(self.session, chain_id, user_id)
            if stage == "perf_cases"
            else []
        )
        from testing_agent.domain.perf_audit import assessment

        artifact = json.loads(content)
        result = review(stage, src, artifact, envs)
        result["audit"] = assessment(stage, artifact, result, (context or {}).get("perfAudit"))
        return result

    async def load_candidate(
        self, requirement_id: str, kind: DesignKind, stage: str, candidate_id: str, user_id: str
    ) -> tuple[AiGenerationCandidate, bool]:
        scope = await self.scope(requirement_id, kind, stage, user_id)
        if scope is None:
            raise ErrNotFound()
        candidate = await get_stage_candidate(
            self.session, chain_id=scope[0], stage_id=scope[1], candidate_id=candidate_id
        )
        if candidate is None:
            raise ErrNotFound()
        current_id = await current_source_candidate_id(
            self.session, chain_id=scope[0], stage_id=scope[1]
        )
        return candidate, candidate.candidate_id == current_id

    async def detail(
        self, requirement_id: str, kind: DesignKind, stage: str, candidate_id: str, user_id: str
    ) -> CandidateDetailView:
        candidate, is_current = await self.load_candidate(
            requirement_id, kind, stage, candidate_id, user_id
        )
        return CandidateDetailView.model_validate(
            {
                "agent_check": await browser_check(self.session, candidate)
                if kind == "function"
                else None,
                "candidate_id": candidate.candidate_id,
                "snapshot_id": candidate.snapshot_id,
                "candidate_token": candidate.candidate_token,
                "current_attempt_id": candidate.current_attempt_id,
                "derived_from_candidate_id": candidate.derived_from_candidate_id,
                "disposition": candidate.disposition,
                "generation_mode": candidate.generation_mode,
                "frozen_at": candidate.frozen_at,
                "created_by": candidate.created_by,
                "created_at": candidate.created_at,
                "is_current": is_current,
                "blocking_references": await find_candidate_blocking_references(
                    self.session, requirement_id=requirement_id, candidate_id=candidate_id
                ),
                "api_match_context": (
                    (candidate.source_snapshot_json or {}).get("source") or {}
                ).get("apiMatchContext"),
                "api_match_case_sources": (candidate.context_json or {}).get("apiMatchCaseSources"),
                "api_match_design_coverage": (candidate.context_json or {}).get(
                    "apiMatchDesignCoverage"
                ),
                "perf_review": await self._perf_review(
                    stage,
                    candidate.chain_id,
                    user_id,
                    candidate.source_snapshot_json,
                    candidate.content,
                    candidate.context_json,
                ),
                "content": candidate.content,
                "format": candidate.format,
                "ui_recorded_cases": (
                    (candidate.source_snapshot_json or {}).get("config") or {}
                ).get("uiRecordedCases")
                if stage == "ui_yaml"
                else None,
                "source_inputs": _ui_source(kind, candidate.source_snapshot_json),
                "material_content": _material_content(kind, stage, candidate.source_snapshot_json),
                "source_trace": _source_trace(candidate.source_manifest_json),
                "basis_sources": basis_sources(candidate.source_manifest_json),
            }
        )

    async def current(
        self, requirement_id: str, kind: DesignKind, stage: str, user_id: str
    ) -> CurrentStageView:
        scope = await self.scope(requirement_id, kind, stage, user_id)
        if scope is None:
            if stage in HISTORICAL_STAGES:
                material = await self.scope(requirement_id, kind, "extracting_text", user_id)
                if material is not None:
                    # The first dispatch allocates the real slot and its adoption token.
                    return CurrentStageView(
                        stage=stage, current_token=f"uninitialized:{material[1]}"
                    )
            raise ErrNotFound()
        row = await read_current_stage(self.session, chain_id=scope[0], stage_id=scope[1])
        if row is None:
            raise ErrNotFound()
        slot, active = row
        trace = _source_trace(slot.source_manifest_json)
        drift = []
        if slot.source_candidate_id and trace:
            versions = await current_source_versions(self.session, requirement_id)
            for used in trace:
                current = versions.get((used.chain_kind, used.stage))
                if current is None or current == (used.candidate_id, used.snapshot_id):
                    continue
                drift.append(
                    UpstreamDriftView(
                        chain_kind=used.chain_kind,
                        stage=used.stage,
                        used_candidate_id=used.candidate_id,
                        used_snapshot_id=used.snapshot_id,
                        current_candidate_id=current[0],
                        current_snapshot_id=current[1],
                        status="outdated" if current[0] else "cleared",
                    )
                )
        return CurrentStageView(
            stage=stage,
            current_token=slot.content_token,
            imported_function_keys=await imported_function_keys(
                self.session, requirement_id, slot.source_candidate_id
            )
            if kind == "function" and stage == "detailed_cases"
            else [],
            candidate_id=slot.source_candidate_id,
            source_attempt_id=slot.source_attempt_id,
            content=slot.content,
            format=slot.format,
            invalidated_at=slot.invalidated_at,
            invalidated_reason=slot.invalidated_reason,
            active=active,
            perf_review=await self._perf_review(
                stage, scope[0], user_id, slot.source_snapshot_json, slot.content, slot.context_json
            ),
            perf_datasets=[
                plan["id"] + ":" + d["key"]
                for plan in (
                    ((slot.source_snapshot_json or {}).get("config") or {}).get("perfInput") or {}
                )
                .get("design", {})
                .get("plans", [])
                for d in plan["datasets"]
            ]
            if stage == "perf_cases"
            else [],
            ui_recorded_cases=((slot.source_snapshot_json or {}).get("config") or {}).get(
                "uiRecordedCases"
            )
            if stage == "ui_yaml"
            else None,
            source_inputs=_ui_source(kind, slot.source_snapshot_json),
            material_content=_material_content(kind, stage, slot.source_snapshot_json),
            source_trace=trace,
            upstream_drift=drift,
            basis_sources=basis_sources(slot.source_manifest_json),
        )
