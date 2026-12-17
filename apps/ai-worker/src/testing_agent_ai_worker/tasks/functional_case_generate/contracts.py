"""Strict contracts for newly generated functional artifacts (not legacy inputs)."""

from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

Text = Annotated[str, StringConstraints(min_length=1, pattern=r"\S")]


class Contract(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False)


def reject(loc, message, value):
    raise ValidationError.from_exception_data(
        "Output",
        [
            {
                "type": "value_error",
                "loc": loc,
                "input": value,
                "ctx": {"error": ModelContractError(message)},
            }
        ],
    )


class ScopeEntry(Contract):
    id: Text
    sourceBlockIds: list[Text]
    basisStatus: Literal["confirmed", "inferred", "unconfirmed"]

    @model_validator(mode="after")
    def source_required(self):
        if len(self.sourceBlockIds) != len(set(self.sourceBlockIds)):
            raise ValueError("duplicate sourceBlockIds")
        if self.basisStatus != "unconfirmed" and not self.sourceBlockIds:
            raise ValueError("confirmed and inferred entries require sourceBlockIds")
        return self


class ScopeObject(ScopeEntry):
    name: Text
    type: Text
    description: Text


class ScopeImpact(ScopeEntry):
    testObjectIds: list[Text]
    area: Text
    impact: Text


class ScopeRisk(ScopeEntry):
    testObjectIds: list[Text]
    impactAreaIds: list[Text]
    description: Text


class ScopeQuestion(Contract):
    id: Text
    question: Text
    testObjectIds: list[Text]
    impactAreaIds: list[Text]
    riskIds: list[Text]
    sourceBlockIds: list[Text]
    sourceQuestionIds: list[Text]


class TestScopeAnalysisOutput(Contract):
    schemaVersion: Literal["1.0"]
    artifactType: Literal["test_scope_impact_risk"]
    testObjects: list[ScopeObject]
    impactAreas: list[ScopeImpact]
    risks: list[ScopeRisk]
    openQuestions: list[ScopeQuestion]

    @model_validator(mode="after")
    def references(self):
        groups = {
            name: getattr(self, name)
            for name in ("testObjects", "impactAreas", "risks", "openQuestions")
        }
        ids = {}
        for name, entries in groups.items():
            values = [entry.id for entry in entries]
            if len(values) != len(set(values)):
                raise ValueError(f"{name}: duplicate IDs")
            ids[name] = set(values)
        for name, entries in groups.items():
            for entry in entries:
                for field, target in (
                    ("testObjectIds", "testObjects"),
                    ("impactAreaIds", "impactAreas"),
                    ("riskIds", "risks"),
                ):
                    refs = getattr(entry, field, [])
                    if len(refs) != len(set(refs)) or not set(refs) <= ids[target]:
                        raise ValueError(f"{name}/{entry.id}: invalid {field}")
                for field in ("sourceBlockIds", "sourceQuestionIds"):
                    refs = getattr(entry, field, [])
                    if len(refs) != len(set(refs)):
                        raise ValueError(f"{name}/{entry.id}: duplicate {field}")
        return self


class EvidenceRefs(Contract):
    issue: Text
    suggestion: Text
    materialBlockIds: list[Text]
    testObjectIds: list[Text]
    impactAreaIds: list[Text]
    riskIds: list[Text]
    materialQuestionIds: list[Text]
    scopeQuestionIds: list[Text]


class TraceableReviewIssue(EvidenceRefs):
    kind: Literal["unsupported", "missing", "granularity", "classification"]
    targetType: Literal["testPoint", "missing"]
    targetId: str | None


class CaseReviewIssue(EvidenceRefs):
    kind: Literal[
        "unsupported_expectation",
        "unmet_target",
        "unreachable_step",
        "missing_preparation",
        "duplicate_candidate",
        "readability",
        "clarification",
    ]
    testPointIds: list[Text]
    caseIds: list[Text]
    impact: Text


class DuplicateDecision(Contract):
    groupId: Text
    relation: Literal["equivalent", "partial", "distinct", "uncertain"]
    caseIds: list[Text]
    reason: Text


class DuplicateReview(Contract):
    decisions: list[DuplicateDecision]


class CaseReview(Contract):
    issues: list[CaseReviewIssue]


class EvidenceReview(CaseReview):
    verifiedCriteria: list[Text]
    triggerSteps: list[Annotated[int, Field(ge=0)]]


class TraceableReview(Contract):
    issues: list[TraceableReviewIssue]


class AtomicCheck(Contract):
    action: Text
    expected: Text


class CoverageGoal(Contract):
    context: Text
    checks: Annotated[list[AtomicCheck], Field(min_length=1)]
    materialBlockIds: Annotated[list[Text], Field(min_length=1)]


class CoverageInventory(Contract):
    goals: list[CoverageGoal]


class SourceInventory(CoverageInventory):
    nonGoals: dict[Text, Text] = Field(default_factory=dict)


class CoverageReview(TraceableReview):
    matches: dict[Text, list[Text]]
    excluded: dict[Text, Text]


class RiskCoverageReview(CoverageReview):
    riskMatches: dict[Text, list[Text]]
    riskExclusions: dict[Text, Text]


class TargetAudit(Contract):
    verified: list[Text]
    gaps: dict[Text, Text]


class TargetProof(Contract):
    caseId: Text
    trigger: Annotated[int, Field(gt=0)]
    observation: Annotated[int, Field(gt=0)]
    triggerQuote: Text
    resultQuote: Text


class TargetDispute(Contract):
    proofs: dict[Text, Annotated[list[TargetProof], Field(min_length=1)]]
    gaps: dict[Text, Text]


class FeedbackItem(Contract):
    kind: Literal["fact", "scope", "superseded", "ignore", "conflict"]
    quote: Text
    statement: Text


class FeedbackDecisions(Contract):
    items: dict[Text, Annotated[list[FeedbackItem], Field(min_length=1)]]


class ExpectationChange(Contract):
    reason: Text
    action: Text | None
    expected: Text | None


class BasisAudit(Contract):
    sources: dict[Text, list[Text]]
    changes: dict[Text, ExpectationChange]


class BasisDecision(Contract):
    quote: Text | None
    additionalQuotes: dict[Text, Text] = Field(default_factory=dict)
    verdict: Literal["apply", "dismiss", "review"]
    reason: Text


class BasisReview(Contract):
    decisions: dict[Text, BasisDecision]


class SharedStep(Contract):
    action: Text
    sources: Annotated[list[Text], Field(min_length=1)]


class SharedPath(Contract):
    groupId: Text
    title: Text
    members: Annotated[list[Text], Field(min_length=2, max_length=4)]
    steps: Annotated[list[SharedStep], Field(min_length=1, max_length=6)]


class ExecutionPlan(Contract):
    plans: list[SharedPath]


class PathDecision(Contract):
    planId: Text
    approve: bool
    reason: Text


class ExecutionReview(Contract):
    decisions: list[PathDecision]


class AssertionStep(Contract):
    assertion: Text
    step: Annotated[int, Field(gt=0)]


class EvidenceOwner(AssertionStep):
    caseId: Text


class EvidenceBindings(Contract):
    bindings: dict[Text, Annotated[list[EvidenceOwner], Field(min_length=1)]]
    gaps: dict[Text, Text]


class AssertionReview(Contract):
    unchanged: list[Text]
    revised: dict[Text, Annotated[list[AssertionStep], Field(min_length=1)]]
    unresolved: dict[Text, Text]


class StepAudit(BasisAudit):
    assertions: AssertionReview


class GeneratedCase(Contract):
    # Accepted so a model that echoes an ID is not repaired, but never kept: identity is
    # issued by `case_ids.assign_case_ids` after validation.
    case_id: str | None = Field(default=None, exclude=True)
    criterionSteps: dict[Text, Annotated[int, Field(gt=0)]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    generationTargetId: Text | None = Field(default=None, exclude_if=lambda value: value is None)
    case_module: Text
    case_title: Text
    case_type: Literal[
        "功能测试",
        "性能测试",
        "配置相关",
        "安装部署",
        "安全测试",
        "接口测试",
        "单元测试",
        "其他",
        "异常测试",
        "兼容性测试",
        "升级测试",
        "资料测试",
        "可靠性测试",
        "易用性/体验测试",
        "规格一致性测试",
        "长稳测试",
        "可维/可服测试",
    ]
    priority: Literal["1", "2", "3", "4"]
    precondition: list[Text]
    test_steps: Annotated[list[Text], Field(min_length=1)]
    expected_results: Annotated[list[Text], Field(min_length=1)]

    @field_validator("precondition", "test_steps", "expected_results")
    @classmethod
    def numbering(cls, value):
        for i, line in enumerate(value, 1):
            if not line.startswith(f"{i}. ") or not line[len(f"{i}. ") :].strip():
                raise ValueError(f"item {i - 1} must start with '{i}. ' followed by content")
        return value

    @model_validator(mode="after")
    def paired_steps(self):
        if len(self.test_steps) != len(self.expected_results):
            reject(
                ("expected_results",),
                "test_steps and expected_results must have equal lengths",
                self.expected_results,
            )
        return self


class RemovedCase(Contract):
    """A current case a revision intentionally drops, with the reason."""

    caseId: Text
    reason: Text


StepNumbers = Annotated[list[Annotated[int, Field(gt=0)]], Field(min_length=1)]


class Branch(Contract):
    caseId: Text
    branch: Text
    steps: StepNumbers


class CandidateBranch(Branch):
    sourceSteps: StepNumbers


class JointReview(Contract):
    groups: dict[Text, Annotated[list[CandidateBranch], Field(min_length=2)]]


class GapResolution(Contract):
    existing: Text | Annotated[list[Branch], Field(min_length=2)] | None
    case: GeneratedCase | None
    reason: Text


class GapRepairs(Contract):
    repairs: dict[Text, GapResolution]


class ExtraStep(Contract):
    action: Text
    expected: Text


class Insertion(Contract):
    caseId: Text
    preparation: Text | None = None
    afterStep: Annotated[int, Field(ge=0)]
    steps: Annotated[list[ExtraStep], Field(min_length=1, max_length=4)]


class PlannedRepair(GapResolution):
    insert: Insertion | None = None
    pointId: Text | None = None
    quote: Text | None = None


class LibraryMatches(Contract):
    matches: dict[Text, list[Text]]


class RepairOptions(Contract):
    complete: list[Text]
    extend: list[Text]
    joint: Annotated[list[Branch], Field(min_length=2)] | None = None


class RepairInventory(Contract):
    options: dict[Text, RepairOptions]


class ExtensionAnchor(Contract):
    step: Annotated[int, Field(ge=1)]
    quote: Text


class ExtensionReview(Contract):
    checks: dict[Text, dict[Text, ExtensionAnchor | None]]


class PathRepairs(Contract):
    repairs: dict[Text, PlannedRepair]


class SharedObservation(Contract):
    members: Annotated[list[Text], Field(min_length=2)]
    common: Text
    keep: Text


class SharedObservations(Contract):
    groups: list[SharedObservation]


class CoverageGap(Contract):
    blockId: Text
    target: Text
    reason: Text
    pointId: Text | None


class MatchPair(Contract):
    drop: Text
    keep: Text


class FinalCoverage(Contract):
    gaps: list[CoverageGap]
    overlaps: list[MatchPair]


class Transfer(Contract):
    approve: bool
    steps: list[Annotated[int, Field(gt=0)]]
    reason: Text


class TransferReview(Contract):
    decisions: dict[Text, Transfer]


class SupplementalAssertion(Contract):
    assertion: Text
    pointId: Text | None


class SupplementalSplit(Contract):
    parts: dict[Text, Annotated[list[SupplementalAssertion], Field(min_length=1)]]


class RetentionDecision(Contract):
    hold: bool
    reason: Text
    evidence: list[Text]


class RetentionReview(Contract):
    decisions: dict[Text, RetentionDecision]


class CasePlanningGroup(Contract):
    pointIds: Annotated[list[Text], Field(min_length=1)]
    module: str | None = Field(
        default=None,
        description="代表点有冻结模块时可省略。无冻结模块的纯历史补测组须填非空模块名。",
    )
    findingId: Text | None
    reason: Text


class CasePlanningOutput(Contract):
    groups: list[CasePlanningGroup]


class DetailedCasesOutput(Contract):
    cases: list[GeneratedCase]
    # A revision declares what it removes; every other current case must stay in `cases`.
    # Left out when the model does not mention it, so ordinary output is unchanged.
    removedCases: list[RemovedCase] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    @model_validator(mode="after")
    def duplicates(self):
        seen = set()
        for i, case in enumerate(self.cases):
            key = (
                case.case_module.strip().casefold(),
                case.case_title.strip().casefold(),
            )
            if key in seen:
                reject(
                    ("cases", i, "case_title"),
                    "duplicate module/title",
                    case.case_title,
                )
            seen.add(key)
        return self


class MainPath(Contract):
    path_id: Text
    case_ids: Annotated[list[Text], Field(min_length=2)]


class RelationEdge(Contract):
    edge_id: Text
    from_case_id: Text
    to_case_id: Text
    relation_type: Literal["next", "branch"]
    order: Annotated[int, Field(gt=0)]


class RelationAnalysisOutput(Contract):
    schema_version: Literal["2.0"]
    main_paths: list[MainPath]
    edges: list[RelationEdge]

    @model_validator(mode="after")
    def graph_structure(self):
        path_ids = [path.path_id for path in self.main_paths]
        if len(path_ids) != len(set(path_ids)):
            reject(("main_paths",), "path_id 重复", path_ids)
        sequences: set[tuple[str, ...]] = set()
        for index, path in enumerate(self.main_paths):
            if len(path.case_ids) != len(set(path.case_ids)):
                reject(
                    ("main_paths", index, "case_ids"),
                    "主骨内 case_id 重复",
                    path.case_ids,
                )
            sequence = tuple(path.case_ids)
            if sequence in sequences:
                reject(
                    ("main_paths", index),
                    "重复输出完全相同的主骨序列",
                    path.case_ids,
                )
            sequences.add(sequence)
        edge_ids = [edge.edge_id for edge in self.edges]
        if len(edge_ids) != len(set(edge_ids)):
            reject(("edges",), "edge_id 重复", edge_ids)
        directed_pairs: set[tuple[str, str]] = set()
        next_pairs: set[tuple[str, str]] = set()
        source_orders: set[tuple[str, int]] = set()
        for index, edge in enumerate(self.edges):
            if edge.from_case_id == edge.to_case_id:
                reject(("edges", index), "不允许自环", edge.edge_id)
            pair = (edge.from_case_id, edge.to_case_id)
            if pair in directed_pairs:
                reject(("edges", index), "同一有向端点对只允许一条边", pair)
            directed_pairs.add(pair)
            source_order = (edge.from_case_id, edge.order)
            if source_order in source_orders:
                reject(
                    ("edges", index, "order"),
                    "同一起点的出线 order 重复",
                    edge.order,
                )
            source_orders.add(source_order)
            if edge.relation_type == "next":
                next_pairs.add(pair)
        for index, path in enumerate(self.main_paths):
            for previous, current in zip(path.case_ids, path.case_ids[1:]):
                if (previous, current) not in next_pairs:
                    reject(
                        ("main_paths", index, "case_ids"),
                        "主骨相邻用例必须有同方向的 next 边",
                        [previous, current],
                    )
        for index, path in enumerate(self.main_paths):
            for other_index, other in enumerate(self.main_paths):
                if len(path.case_ids) >= len(other.case_ids):
                    continue
                if any(
                    other.case_ids[start : start + len(path.case_ids)] == path.case_ids
                    for start in range(len(other.case_ids) - len(path.case_ids) + 1)
                ):
                    reject(
                        ("main_paths", index, "case_ids"),
                        "主骨不能是另一条主骨的连续子路径",
                        path.case_ids,
                    )
        return self


CONTRACTS = {
    "requirement_analysis": TestScopeAnalysisOutput,
    "traceable_case_audit": TraceableReview,
    "coverage_inventory": CoverageInventory,
    "source_inventory": SourceInventory,
    "coverage_review": CoverageReview,
    "risk_coverage": RiskCoverageReview,
    "detailed_cases": DetailedCasesOutput,
    "case_planning": CasePlanningOutput,
    "shared_observations": SharedObservations,
    "library_matches": LibraryMatches,
    "repair_options": RepairInventory,
    "extension_review": ExtensionReview,
    "path_repairs": PathRepairs,
    "gap_repairs": GapRepairs,
    "joint_review": JointReview,
    "final_coverage": FinalCoverage,
    "transfer_review": TransferReview,
    "supplemental_split": SupplementalSplit,
    "retention_review": RetentionReview,
    "case_review": CaseReview,
    "evidence_review": EvidenceReview,
    "evidence_bindings": EvidenceBindings,
    "assertion_review": AssertionReview,
    "target_audit": TargetAudit,
    "target_dispute": TargetDispute,
    "feedback_decisions": FeedbackDecisions,
    "basis_audit": BasisAudit,
    "step_audit": StepAudit,
    "basis_review": BasisReview,
    "execution_plan": ExecutionPlan,
    "execution_review": ExecutionReview,
    "duplicate_review": DuplicateReview,
    "relation_analysis": RelationAnalysisOutput,
}
