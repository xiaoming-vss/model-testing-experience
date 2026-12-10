"""Strict interface configuration selection from b6a49a77 for mixed-version tests."""

from typing import Literal

from pydantic import Field

from testing_agent.schemas.api_dependency_graph import (
    DependencyGraph,
    GraphValidation,
    ScenarioCollectionItem,
    ScenarioGap,
)
from testing_agent.schemas.generation_candidates import CandidateContract, Identifier

CONFIG_VERSION: Literal["api_interface_config/1.0"] = "api_interface_config/1.0"


class BaselineInterfaceConfigSelection(CandidateContract):
    schema_version: Literal["api_interface_config/1.0"] = CONFIG_VERSION
    interface_ids: list[Identifier] = Field(default_factory=list)
    sources: dict[Identifier, Literal["automatic", "manual"]] = Field(default_factory=dict)
    excluded_interface_ids: list[Identifier] = Field(default_factory=list)
    match_reasons: dict[Identifier, str] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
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

    def apply(self, add: list[str], remove: list[str]) -> "BaselineInterfaceConfigSelection":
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
                "match_reasons": {
                    item: self.match_reasons[item] for item in ids if item in self.match_reasons
                },
            }
        )

    def merge(self, matched: set[str], available: set[str]) -> "BaselineInterfaceConfigSelection":
        kept = [item for item in self.interface_ids if item in available]
        added = sorted(matched - set(kept) - set(self.excluded_interface_ids))
        return self.model_copy(
            update={
                "interface_ids": kept + added,
                "sources": {
                    **{item: self.sources[item] for item in kept},
                    **dict.fromkeys(added, "automatic"),
                },
                "match_reasons": {
                    item: self.match_reasons[item] for item in kept if item in self.match_reasons
                },
            }
        )
