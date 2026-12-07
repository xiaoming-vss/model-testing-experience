"""Browser graph and frozen scenario-collection contracts."""

from typing import Annotated, Literal

from pydantic import (
    Field,
    JsonValue,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    StringConstraints,
)

from testing_agent.schemas.api_interface_match import Id, MatchCommand, Text
from testing_agent.schemas.generation_candidates import CandidateContract, Identifier

Scalar = StrictStr | StrictBool | StrictInt | StrictFloat
InputName = Annotated[str, StringConstraints(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")]
MAX_POINTER_LENGTH = 512
Pointer = Annotated[str, StringConstraints(min_length=1, max_length=MAX_POINTER_LENGTH)]


class GraphProvenance(CandidateContract):
    source: Literal["automatic", "manual"] = "manual"
    evidence_refs: list[Text] = Field(default_factory=list, max_length=50)
    note: Text | None = None


class Position(CandidateContract):
    x: float = Field(allow_inf_nan=False)
    y: float = Field(allow_inf_nan=False)


class GraphStep(GraphProvenance):
    step_id: Id
    interface_id: Identifier
    record_version: int | None = Field(default=None, ge=1, strict=True)
    definition_digest: Id | None = None
    position: Position | None = None


class GraphBinding(CandidateContract):
    from_pointer: Pointer
    to_pointer: Pointer


class GraphCondition(CandidateContract):
    pointer: Pointer
    equals: Scalar
    constraint_id: Id | None = Field(default=None, exclude_if=lambda value: value is None)


class GraphDependency(GraphProvenance):
    dependency_id: Id
    from_step_id: Id
    to_step_id: Id
    kind: Literal["sequence", "data", "state"]
    binding: GraphBinding | None = None
    condition: GraphCondition | None = None


class ScenarioInput(CandidateContract):
    name: InputName
    step_id: Id
    to_pointer: Pointer


class BusinessPreconditionReview(CandidateContract):
    step_id: Id
    constraint_id: Id
    definition_digest: Id
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]


class GraphScenario(CandidateContract):
    scenario_id: Id
    title: Text
    target_step_id: Id | None = None
    steps: list[GraphStep] = Field(default_factory=list, max_length=150)
    dependencies: list[GraphDependency] = Field(default_factory=list, max_length=300)
    inputs: list[ScenarioInput] = Field(default_factory=list, max_length=300)
    business_reviews: list[BusinessPreconditionReview] = Field(
        default_factory=list, max_length=300, exclude_if=lambda value: not value
    )


class DependencyGraph(CandidateContract):
    schema_version: Literal["api_dependency_graph/1.0"] = "api_dependency_graph/1.0"
    scenarios: list[GraphScenario] = Field(default_factory=list, max_length=100)


class ScenarioGap(CandidateContract):
    code: str
    detail: str
    step_id: str | None = None
    dependency_id: str | None = None
    field: str | None = None
    constraint_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    verification_mode: Literal["runtime_state", "external_fact"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )


class ScenarioValidation(CandidateContract):
    scenario_id: Id
    status: Literal["ready", "incomplete", "invalid"]
    execution_order: list[str] = Field(default_factory=list)
    gaps: list[ScenarioGap] = Field(default_factory=list)


class GraphValidation(CandidateContract):
    scenarios: list[ScenarioValidation]


class ScenarioCollectionSource(CandidateContract):
    candidate_id: Identifier
    content_token: Identifier
    scenario_id: Id
    # Omission and false keep the pre-guard import receipt signature.
    require_current: StrictBool = Field(default=False, exclude_if=lambda value: not value)


class ScenarioCollectionImport(ScenarioCollectionSource, MatchCommand):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class ScenarioRequest(CandidateContract):
    method: str
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    query: dict[str, str] = Field(default_factory=dict)
    body: JsonValue = None
    body_type: str


class ScenarioBinding(CandidateContract):
    name: str
    target: list[str]
    value_type: str
    external: bool


class ScenarioExtractRule(CandidateContract):
    name: str
    source: Literal["body_jsonpointer"] = "body_jsonpointer"
    source_expr: str
    var_key: str
    value_type: str


class ScenarioAssertRule(CandidateContract):
    name: str
    assert_source: Literal["status_code", "body_jsonpointer"]
    comparator: Literal["eq", "json_eq"]
    expected_value: Scalar
    target_expr: str


class ScenarioCollectionItem(CandidateContract):
    step_id: Id
    interface_id: Identifier
    name: str
    step: GraphStep
    request: ScenarioRequest
    bindings: list[ScenarioBinding] = Field(default_factory=list)
    extract_rules: list[ScenarioExtractRule] = Field(default_factory=list)
    assert_rules: list[ScenarioAssertRule] = Field(default_factory=list)


class ScenarioCollectionPreview(ScenarioCollectionSource):
    title: str
    inputs: list[ScenarioInput]
    items: list[ScenarioCollectionItem]


class ScenarioCollectionReceipt(CandidateContract):
    collection_id: Identifier
    imported_case_count: int
    replayed: bool
