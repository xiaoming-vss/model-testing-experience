"""Browser contracts for the requirement's interface configuration stage."""

from typing import Annotated, Literal

from pydantic import Field, model_validator

from testing_agent.schemas.api_dependency_graph import DependencyGraph, GraphValidation
from testing_agent.schemas.api_interface_match import Id, MatchCommand, StartMatch
from testing_agent.schemas.generation_candidates import (
    CandidateContract,
    CandidateDetailView,
    CandidateSummaryView,
    CurrentStageView,
    Identifier,
)

MATCH_EVIDENCE_QUOTE_LIMIT = 800


class InterfaceMatchEvidence(CandidateContract):
    source_block_id: Id
    locator: str
    quote: str = Field(min_length=1, max_length=MATCH_EVIDENCE_QUOTE_LIMIT)


class InterfaceConfigItem(CandidateContract):
    interface_id: Identifier
    source: Literal["automatic", "manual"]
    availability: Literal["available", "unavailable"]
    name: str = ""
    method: str = ""
    path: str = ""
    full_path: str = ""
    software_repository_id: str = ""
    software_repository_name: str = ""
    record_version: int | None = None
    definition_digest: str | None = None
    match_reason: str | None = Field(default=None, exclude_if=lambda value: value is None)
    match_evidence: InterfaceMatchEvidence | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class MatchReportMaterial(CandidateContract):
    source_block_id: Identifier
    locator: str
    quote: str = ""


class MatchReportField(CandidateContract):
    dimension: str
    field_path: str | None = Field(default=None, exclude_if=lambda value: value is None)
    note: str
    judgment: Literal["supports", "matches"]


class MatchReportQuote(CandidateContract):
    locator: str
    quote: str


class MatchReportCoverage(CandidateContract):
    interface_id: Identifier
    fit: Literal["direct", "semantic", "possible"]
    version_changed: bool = False
    fields: list[MatchReportField] = Field(default_factory=list)
    # Differences the summary could not prove are counted, never shown as evidence.
    unverified_fields: int = Field(default=0, exclude_if=lambda value: not value)
    quotes: list[MatchReportQuote] = Field(default_factory=list)


MatchReportCandidateStatus = Literal["ready", "drifted", "needs_choice", "unbound"]


class MatchReportCandidate(CandidateContract):
    """An interface that explains why an action is still uncovered.

    ``status`` separates the interfaces the user can add right now (``ready``),
    the hits whose definition changed after the frozen match (``drifted``), the
    summary assessments the evidence rule could not back (``needs_choice``), and
    the hits that are no longer bound to this project (``unbound``, not addable).
    """

    interface_id: Identifier
    name: str = ""
    method: str = ""
    path: str = ""
    software_repository_name: str = ""
    fit: Literal["direct", "semantic", "possible"]
    status: MatchReportCandidateStatus = "ready"
    # Already in the current selection: the assessment says it may cover the action,
    # but the evidence rule did not prove it.
    selected: bool = False
    record_version: int | None = Field(default=None, exclude_if=lambda value: value is None)
    # The version the frozen match saw; only drifted candidates carry a different one.
    matched_record_version: int | None = Field(default=None, exclude_if=lambda value: value is None)


class MatchReportAction(CandidateContract):
    action_id: Identifier
    order: int
    scenario_id: Identifier
    scenario_title: str
    verb: str
    object: str
    required: bool
    material: list[MatchReportMaterial] = Field(default_factory=list)
    coverage: list[MatchReportCoverage] = Field(default_factory=list)
    candidates: list[MatchReportCandidate] = Field(default_factory=list)
    reason_code: str | None = Field(default=None, exclude_if=lambda value: value is None)
    reason_detail: str | None = Field(default=None, exclude_if=lambda value: value is None)


class InterfaceConfigMatchReport(CandidateContract):
    """Read-only projection of the frozen match that produced this selection.

    Coverage is recomputed from the frozen match evidence against the current
    interface selection, so edits and removals change the report without
    rewriting the stored match result.
    """

    actions: list[MatchReportAction]


class InterfaceConfigView(CandidateContract):
    schema_version: Literal["api_interface_config/1.0"] = "api_interface_config/1.0"
    interface_ids: list[Identifier]
    items: list[InterfaceConfigItem]
    graph: DependencyGraph | None = None
    validation: GraphValidation | None = None
    match_report: InterfaceConfigMatchReport | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class LegacySource(CandidateContract):
    kind: Literal["manual_task", "confirmed_match"]
    task_id: Identifier | None = None
    confirmation_id: Identifier | None = None
    expected_seed_token: str = Field(min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_identity(self):
        if self.kind == "manual_task" and self.task_id and not self.confirmation_id:
            return self
        if self.kind == "confirmed_match" and self.confirmation_id and not self.task_id:
            return self
        raise ValueError("请选择明确的历史来源")


class LegacySeedSummary(CandidateContract):
    kind: Literal["manual_task", "confirmed_match"]
    task_id: Identifier
    confirmation_id: Identifier | None = None
    run_id: Identifier | None = None
    seed_token: str
    interface_count: int


class LegacySeed(LegacySeedSummary):
    interface_config: InterfaceConfigView


class LegacySeedList(CandidateContract):
    items: list[LegacySeedSummary]
    total: int
    page: int
    page_size: int


class ConfigCapabilities(CandidateContract):
    unified_enabled: bool
    match_enabled: bool
    dependency_graph_enabled: bool = False


class ConfigProfileRepositoryRef(CandidateContract):
    software_repository_id: Identifier
    name: str = ""
    role: Literal["backend", "fullstack"]


class ConfigProfileContext(CandidateContract):
    has_adopted_profile: bool
    profile_candidate_id: Identifier | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    invalidated: bool = False
    backend_repositories: list[ConfigProfileRepositoryRef] = Field(default_factory=list)


class ConfigCurrent(CurrentStageView):
    profile_context: ConfigProfileContext | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    capabilities: ConfigCapabilities
    interface_config: InterfaceConfigView | None = None
    legacy_seed: LegacySeed | None = None
    legacy_match_run_id: Identifier | None = None
    legacy_source_state: Literal["none", "unique", "ambiguous"]
    auto_capture_blocked_reason: (
        Literal["disabled", "stage_active", "ambiguous_legacy_source"] | None
    ) = None


class ConfigContinuation(CandidateContract):
    candidate_id: Identifier
    snapshot_id: Identifier
    content_token: Identifier
    attempt_id: Identifier | None = None
    error_code: str = ""
    error_message: str = ""


class ConfigContinuationRead(CandidateContract):
    continuation: ConfigContinuation | None


class ConfigAdoptedSource(CandidateContract):
    candidate_id: Identifier
    content_token: Identifier


class ConfigDetail(CandidateDetailView):
    interface_config: InterfaceConfigView
    interface_count: int
    editable: bool
    empty_from_capture: bool = Field(default=False, exclude_if=lambda value: not value)
    adopted_source: ConfigAdoptedSource | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class ConfigSummary(CandidateSummaryView):
    interface_count: int


class ConfigList(CandidateContract):
    items: list[ConfigSummary]
    total: int
    page: int
    page_size: int


class ConfigMutationReceipt(CandidateContract):
    """Write receipt: candidate identity and version, never the candidate detail."""

    candidate_id: Identifier
    candidate_token: Identifier
    snapshot_id: Identifier
    current_attempt_id: Identifier | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    replayed: bool = False


class CurrentBase(CandidateContract):
    kind: Literal["current"]
    expected_current_token: Identifier


class CandidateBase(CandidateContract):
    kind: Literal["candidate"]
    candidate_id: Identifier
    expected_candidate_token: Identifier
    expected_attempt_id: Identifier


class LegacyBase(CandidateContract):
    kind: Literal["legacy"]
    legacy_source: LegacySource


class ConfigRun(StartMatch):
    base: (
        Annotated[CurrentBase | CandidateBase | LegacyBase, Field(discriminator="kind")] | None
    ) = None
    retry_attempt_id: Identifier | None = None

    @model_validator(mode="after")
    def validate_base(self):
        if self.base and self.retry_attempt_id:
            raise ValueError("重试与新基准互斥")
        return self


class ConfigRunReceipt(CandidateContract):
    request_id: str
    attempt_id: Identifier
    status: Literal["queued", "failed"]
    replayed: bool


class ConfigAttempt(CandidateContract):
    attempt_id: Identifier
    status: Literal["queued", "running", "succeeded", "empty", "failed"]
    candidate_id: Identifier | None = None
    error_code: str = ""
    error_message: str = ""
    warnings: list[str] = Field(default_factory=list)


class ConfigAttemptRead(CandidateContract):
    attempt: ConfigAttempt | None


class ConfigDelta(MatchCommand):
    add_interface_ids: list[Identifier] = Field(default_factory=list, max_length=1000)
    remove_interface_ids: list[Identifier] = Field(default_factory=list, max_length=1000)
    graph: DependencyGraph | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def validate_delta(self):
        if set(self.add_interface_ids) & set(self.remove_interface_ids):
            raise ValueError("同一个接口不能同时添加和移除")
        return self


class ConfigCreate(ConfigDelta):
    interface_ids: list[Identifier] | None = Field(default=None, max_length=1000)
    legacy_source: LegacySource | None = None

    @model_validator(mode="after")
    def validate_seed(self):
        if self.interface_ids is not None and self.legacy_source is not None:
            raise ValueError("初始清单与历史来源互斥")
        return self


class ConfigEdit(ConfigDelta):
    expected_candidate_token: Identifier
    expected_attempt_id: Identifier


class ConfigPatch(ConfigEdit):
    @model_validator(mode="after")
    def validate_operation(self):
        if not self.add_interface_ids and not self.remove_interface_ids and self.graph is None:
            raise ValueError("请提交至少一个接口变更")
        return self
