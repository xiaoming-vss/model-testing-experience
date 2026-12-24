"""Build one worker snapshot from a verified candidate source closure."""

import json
from copy import deepcopy
from typing import Any

from testing_agent.domain.api_interface_config import CONFIG_REF
from testing_agent.domain.generation_chain import (
    API_INTERFACE_CONFIG,
    HISTORICAL_STAGES,
    HISTORICAL_TEST_STAGE,
    STAGE_CONFIG_FIELDS,
    artifact_value,
    kind_for_stage,
    optional_upstream_stages,
    stage_names,
)
from testing_agent.domain.generation_root_fingerprints import (
    IncompleteRootInput,
    fingerprint_generation_basis,
    fingerprint_root_input,
)
from testing_agent.domain.generation_source_closure import RootSnapshot, SourceClosureError
from testing_agent.domain.request_identity import request_signature
from testing_agent.domain.requirement_artifacts import validate_artifact
from testing_agent.domain.test_scope_analysis import parse_test_scope
from testing_agent.schemas.generation_candidates import CandidateRunRequest, RecordedDispatch
from testing_agent.schemas.requirement_design import DesignKind
from testing_agent.services.ai_task_output import normalize_config_json
from testing_agent.services.functional_requirement_source import (
    FUNCTIONAL_SOURCE_FORMAT,
    FUNCTIONAL_SOURCE_FORMAT_VERSION,
)
from testing_agent.services.generation_source_selection import ResolvedRunSources


def candidate_request_signature(
    *, requirement_id: str, kind: DesignKind, stage: str, request: CandidateRunRequest
) -> str:
    """Bind an idempotent request to its mode, selections and execution inputs."""
    body = request.model_dump(mode="json", by_alias=True, exclude={"request_id"})
    # Existing requests were signed before this optional concurrency guard was
    # introduced. Preserve their replay signature when no guard was supplied.
    if request.resume_review_id is None:
        body.pop("resumeReviewId", None)
    if not request.perf_repository_ids:
        body.pop("perfRepositoryIds", None)
    if not request.include_perf_reference:
        body.pop("includePerfReference", None)
    body.pop("uiSurfaceBrowser", None)
    note = request.recorded.ephemeral_login_note if isinstance(request, RecordedDispatch) else None
    credentials = (
        request.ui_surface_browser.secret_payload() if request.ui_surface_browser else None
    )
    if note:
        credentials = {"loginNote": note.get_secret_value()}
    if credentials:
        # Bind replays without storing credentials or a bare password hash.
        import hashlib
        import hmac

        from testing_agent.core.config import get_settings

        body["uiSurfaceBrowser"] = hmac.new(
            get_settings().integration_key.encode(),
            json.dumps(credentials, sort_keys=True).encode(),
            hashlib.sha256,
        ).hexdigest()
    if request.required_current_source is None:
        body.pop("requiredCurrentSource", None)
    if request.continuation_retry is None:
        body.pop("continuationRetry", None)
    return request_signature(
        "generation-candidate-stage-run",
        {"requirementId": requirement_id, "kind": kind, "stage": stage, "request": body},
    )


def build_candidate_input_snapshot(
    *,
    requirement_id: str,
    kind: DesignKind,
    stage: str,
    request: CandidateRunRequest,
    sources: ResolvedRunSources,
    source: dict[str, Any],
    attachment_hashes: dict[str, str],
    feedback: list[dict[str, str]] | None = None,
    current_cases: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build the exact immutable snapshot for an already-authorized dispatch.

    ``sources`` must be resolved and locked in the same transaction. ``source``
    must be built from server-controlled task and root inputs, not client data.
    The caller must lock and validate those roots and revision attachments.
    """
    if (
        stage not in stage_names(kind)
        or sources.manifest.generation_mode != request.generation_mode
    ):
        raise SourceClosureError("source_conflict")
    selected = {(item.chain_kind, item.stage): item for item in sources.selected_content}
    if set(selected) != {
        (item.chain_kind, item.stage) for item in sources.manifest.selected_sources
    }:
        raise SourceClosureError("source_conflict")
    frozen_selections = {
        (item.chain_kind, item.stage): item for item in sources.manifest.selected_sources
    }
    if request.generation_mode == "trial":
        supplied = {(item.chain_kind, item.stage): item for item in request.source_selections}
        optional = {(kind_for_stage(name), name) for name in optional_upstream_stages(kind, stage)}
        automatic = frozen_selections.keys() - supplied.keys()
        if supplied.keys() - frozen_selections.keys() or any(
            key not in optional or frozen_selections[key].source_kind != "current"
            for key in automatic
        ):
            raise SourceClosureError("source_conflict")
        for key, choice in supplied.items():
            frozen = frozen_selections[key]
            if choice.source_kind != frozen.source_kind or (
                choice.source_kind == "candidate"
                and (
                    choice.candidate_id != frozen.candidate_id
                    or choice.snapshot_id != frozen.snapshot_id
                )
            ):
                raise SourceClosureError("source_conflict")
    source = deepcopy(source)
    if source.get("requirementId") != requirement_id:
        raise SourceClosureError("source_conflict")
    config = deepcopy(normalize_config_json(request.config_json))
    if set(config) & (
        set(STAGE_CONFIG_FIELDS.values())
        | {
            "uiRecordedCases",
            "resultYaml",
            "revisionInstruction",
            "revisionAttachments",
            "reviewDraft",
            "historyCasePlanning",
            "adoptedFeedback",
            "perfInput",
            "apiMatchContext",
            "apiMatchInput",
            "apiMatchDesignCoverage",
            "apiMatchCaseSources",
            CONFIG_REF,
        }
    ):
        raise SourceClosureError("source_conflict")
    if isinstance(request, RecordedDispatch) and request.retry_candidate_id:
        config.update({k: source[k] for k in ("retryCaseIds", "preservedCases")})
    if feedback:
        config["adoptedFeedback"] = feedback
    source["instruction"] = request.instruction or ""
    roots = tuple(
        RootSnapshot(
            item.snapshot_id,
            item.resource_kind,
            item.resource_id,
            item.content_hash,
            item.source_batch_id,
        )
        for item in sources.manifest.root_sources
    )
    root_kind = {
        "requirement_analysis": "requirement_document",
        "api": "api_match_confirmation" if "apiMatchContext" in source else "api_interfaces",
        "ui": "ui_recorded_cases"
        if isinstance(request, RecordedDispatch)
        else "ui_repository_cases",
    }.get(kind)
    if root_kind is not None:
        try:
            actual = fingerprint_root_input(root_kind, source)  # type: ignore[arg-type]
        except IncompleteRootInput as exc:
            raise SourceClosureError("source_unknown") from exc
        if actual not in roots:
            raise SourceClosureError("source_stale")
    if kind == "function":
        material = next(
            (
                item
                for item in sources.closure_content
                if item.chain_kind == "requirement_analysis" and item.stage == "extracting_text"
            ),
            None,
        )
        if material is None:
            raise SourceClosureError("source_unknown")
        try:
            value = validate_artifact(material.content, "document_extraction")
            source["sourceContent"] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        except ValueError as exc:
            raise SourceClosureError("source_unknown") from exc
        source["sourceFormat"] = FUNCTIONAL_SOURCE_FORMAT
        source["sourceFormatVersion"] = FUNCTIONAL_SOURCE_FORMAT_VERSION
    for item in sources.selected_content:
        if (
            stage not in HISTORICAL_STAGES
            and item.chain_kind == kind
            and item.stage in STAGE_CONFIG_FIELDS
            and item.stage != API_INTERFACE_CONFIG
        ):
            config[STAGE_CONFIG_FIELDS[item.stage]] = artifact_value(
                item.stage, item.content, item.format
            )
    if kind == "api" and stage == "generate" and source.get("apiMatchContext") is not None:
        design = selected.get(("api", "api_design"))
        coverage = (design.context or {}).get("apiMatchDesignCoverage") if design else None
        if not isinstance(coverage, dict):
            raise SourceClosureError("source_unknown")
        config["apiMatchDesignCoverage"] = coverage
    history = selected.get(("requirement_analysis", HISTORICAL_TEST_STAGE))
    if kind == "function" and stage == "detailed_cases" and history is not None:
        if not history.frozen_material:
            raise SourceClosureError("source_unknown")
        config["historyCasePlanning"] = {
            "verification": artifact_value(history.stage, history.content, history.format),
            "input": history.frozen_material,
        }
    if kind == "function" and stage == "detailed_cases" and (history is not None or current_cases):
        config.setdefault("historyCasePlanning", {})["currentCases"] = current_cases or []
    analysis = selected.get(("function", "requirement_analysis"))
    if kind == "function" and analysis is not None:
        try:
            parse_test_scope(analysis.content)
        except ValueError as exc:
            raise SourceClosureError("source_unknown") from exc
    if kind == "perf":
        from testing_agent.domain.perf_generation import build_input

        if stage == "perf_scenarios" and ("function", "detailed_cases") in selected:
            from testing_agent.services.ai_task_output import generated_function_cases

            rows = generated_function_cases(selected["function", "detailed_cases"].content)
            source["functionalCases"] = [
                {
                    "caseId": f"functional_{i}",
                    **{
                        k: r[k]
                        for k in (
                            "title",
                            "name",
                            "case_module",
                            "precondition",
                            "steps",
                            "expected",
                        )
                        if k in r
                    },
                }
                for i, r in enumerate(rows, 1)
            ]
        if stage == "perf_cases" and ("api", "generate") in selected:
            from testing_agent.services.import_payload import import_items

            rows = import_items(selected["api", "generate"].content, "cases")
            source["apiCases"] = [
                {
                    k: r[k]
                    for k in ("name", "method", "urlTemplate", "bodyType", "orderNo")
                    if k in r
                }
                for r in rows
                if isinstance(r, dict)
            ]
        config["perfInput"] = build_input(
            stage,
            source,
            {
                item.stage: artifact_value(item.stage, item.content, item.format)
                for item in sources.closure_content
            },
        )
    snapshot: dict[str, Any] = {
        "source": source,
        "config": config,
        "currentOutput": "",
        "llmConnectionId": request.connection_id,
        "requestSignature": candidate_request_signature(
            requirement_id=requirement_id, kind=kind, stage=stage, request=request
        ),
        "candidateInput": sources.manifest.model_dump(mode="json", by_alias=True),
        "candidateProtocol": "single-current/1",
    }
    try:
        snapshot["candidateBasisHash"] = fingerprint_generation_basis(
            kind=kind,
            stage=stage,
            input_snapshot=snapshot,
            roots=roots,
            lineage_hash=sources.manifest.lineage_hash,
            attachment_hashes=attachment_hashes,
        )
    except IncompleteRootInput as exc:
        raise SourceClosureError("source_unknown") from exc
    return snapshot
