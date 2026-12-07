"""Versioned selections and relevance rules for the interface configuration stage."""

from typing import Any, Literal

from pydantic import Field

from testing_agent.domain.api_interface_match import direct_matches
from testing_agent.domain.generation_root_fingerprints import fingerprint_root_input
from testing_agent.schemas.api_dependency_graph import (
    DependencyGraph,
    GraphValidation,
    ScenarioCollectionItem,
    ScenarioGap,
)
from testing_agent.schemas.generation_candidates import CandidateContract, Identifier

CONFIG_VERSION: Literal["api_interface_config/1.0"] = "api_interface_config/1.0"
CONFIG_RUN = "apiInterfaceConfigRun"
CONFIG_REF = "apiInterfaceConfigRef"


class InterfaceConfigSelection(CandidateContract):
    schema_version: Literal["api_interface_config/1.0"] = CONFIG_VERSION
    interface_ids: list[Identifier] = Field(default_factory=list)
    sources: dict[Identifier, Literal["automatic", "manual"]] = Field(default_factory=dict)
    excluded_interface_ids: list[Identifier] = Field(default_factory=list)
    graph: DependencyGraph | None = Field(default=None, exclude_if=lambda value: value is None)
    validation: GraphValidation | None = Field(default=None, exclude_if=lambda value: value is None)
    plans: dict[str, list[ScenarioCollectionItem]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    unresolved: dict[str, list[ScenarioGap]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    removed_steps: dict[str, list[str]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    removed_dependencies: dict[str, list[str]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )

    def apply(self, add: list[str], remove: list[str]) -> "InterfaceConfigSelection":
        excluded = set(self.excluded_interface_ids)
        excluded.update(remove)
        excluded.difference_update(add)
        ids = list(
            dict.fromkeys([*(item for item in self.interface_ids if item not in excluded), *add])
        )
        sources = {item: self.sources.get(item, "manual") for item in ids}
        for item in add:
            sources[item] = "manual"
        return self.model_copy(
            update={
                "interface_ids": ids,
                "sources": sources,
                "excluded_interface_ids": sorted(excluded),
            }
        )

    def merge(self, matched: set[str], available: set[str]) -> "InterfaceConfigSelection":
        kept = [item for item in self.interface_ids if item in available]
        added = sorted(matched - set(kept) - set(self.excluded_interface_ids))
        return self.model_copy(
            update={
                "interface_ids": kept + added,
                "sources": {
                    **{item: self.sources[item] for item in kept},
                    **dict.fromkeys(added, "automatic"),
                },
            }
        )


def configuration_scope(task_id: str, requirement_id: str, project_id: str):
    return fingerprint_root_input(
        "api_interface_config_scope",
        {"taskId": task_id, "requirementId": requirement_id, "projectId": project_id},
    )


def related_interfaces(
    result: dict[str, Any], catalog: list[dict[str, Any]]
) -> tuple[set[str], bool]:
    """Select evidence-backed relevance without requiring definition field evidence."""
    matches, unresolved = related_interfaces_by_action(result, catalog)
    return set().union(*matches.values()), unresolved


def related_interfaces_by_action(
    result: dict[str, Any], catalog: list[dict[str, Any]]
) -> tuple[dict[str, set[str]], bool]:
    evidence = {item["evidenceId"]: item for item in result["evidence"]}
    actions = {
        action["actionId"]: action
        for scenario in result["scenarios"]
        for action in scenario["actions"]
    }
    matches: dict[str, set[str]] = {}
    unresolved_reference = False
    for match in result["actionMatches"]:
        action = actions[match["actionId"]]
        found = matches.setdefault(match["actionId"], set())
        if any(gap["code"] == "direct_reference_unresolved" for gap in match["unresolved"]):
            # The Worker may have removed an out-of-scope reference from the returned action.
            unresolved_reference = True
            continue
        direct = direct_matches(action, evidence, catalog) or set()
        if action["references"] and len(direct) != 1:
            unresolved_reference = True
            continue
        for assessment in match["assessments"]:
            identifier = assessment["candidateRef"]["interfaceId"]
            differences = assessment["differences"]
            if assessment["fit"] == "conflict" or any(
                row["judgment"] == "conflicts" for row in differences
            ):
                continue
            if direct:
                if identifier in direct:
                    found.add(identifier)
                continue
            if assessment["fit"] not in {"semantic", "possible"}:
                continue
            has_material = any(
                evidence[key]["sourceBlockId"] in action["sourceBlockIds"]
                for key in assessment["evidenceIds"]
            )
            has_business_evidence = any(
                row["judgment"] in {"supports", "matches"}
                and row["dimension"].casefold()
                not in {"name", "path", "method", "title", "名称", "路径", "方法", "标题"}
                for row in differences
            )
            if has_material and has_business_evidence:
                found.add(identifier)
    return matches, unresolved_reference
