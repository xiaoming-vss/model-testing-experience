"""Validate graph edits against the scoped API definitions and previous provenance."""

from typing import Any

from testing_agent.domain.api_dependency_graph import STATE_GAP_CODES, compile_graph
from testing_agent.domain.api_interface_config import InterfaceConfigSelection
from testing_agent.schemas.api_dependency_graph import (
    DependencyGraph,
    GraphProvenance,
)
from testing_agent.services.api_interface_match import match_error


def freeze_graph_edit(
    selection: InterfaceConfigSelection,
    submitted: DependencyGraph | None,
    definitions: dict[str, dict[str, Any]],
) -> InterfaceConfigSelection:
    prior = {row.scenario_id: row for row in selection.graph.scenarios} if selection.graph else {}
    proposals = submitted.scenarios if submitted is not None else list(prior.values())
    if len({row.scenario_id for row in proposals}) != len(proposals):
        raise match_error("invalid_dependency_graph")
    removed_steps = {key: set(value) for key, value in selection.removed_steps.items()}
    removed_edges = {key: set(value) for key, value in selection.removed_dependencies.items()}
    unresolved = dict(selection.unresolved)
    scenarios = []
    for row in proposals:
        old = prior.get(row.scenario_id)
        old_steps = {item.step_id: item for item in old.steps} if old else {}
        old_edges = {item.dependency_id: item for item in old.dependencies} if old else {}
        kept = []
        for step in row.steps:
            if step.interface_id not in selection.interface_ids:
                if step.interface_id in selection.excluded_interface_ids and old_steps.get(
                    step.step_id
                ):
                    continue
                raise match_error("invalid_dependency_graph", stepId=step.step_id)
            previous = old_steps.get(step.step_id)
            identity = step.model_dump(exclude={"position"})
            validate_provenance(
                step, identity, previous.model_dump(exclude={"position"}) if previous else None
            )
            definition = definitions.get(step.interface_id)
            if definition is None:
                if previous is None or identity != previous.model_dump(exclude={"position"}):
                    raise match_error("interface_unavailable", conflict=True, stepId=step.step_id)
            else:
                version = definition["recordVersion"]
                digest = definition["definitionDigest"]
                if step.record_version not in (None, version) or step.definition_digest not in (
                    None,
                    digest,
                ):
                    if previous is not None and identity == previous.model_dump(
                        exclude={"position"}
                    ):
                        kept.append(step)
                        continue
                    raise match_error("definition_changed", conflict=True, stepId=step.step_id)
                step = step.model_copy(
                    update={"record_version": version, "definition_digest": digest}
                )
            kept.append(step)
        by_step = {step.step_id: step for step in kept}
        removed = set(old_steps) - by_step.keys()
        dependencies = []
        for edge in row.dependencies:
            old_edge = old_edges.get(edge.dependency_id)
            if old_edge == edge and removed.intersection((edge.from_step_id, edge.to_step_id)):
                continue
            validate_provenance(
                edge, edge.model_dump(), old_edge.model_dump() if old_edge else None
            )
            if edge.source == "automatic" and any(
                by_step.get(key)
                and old_steps.get(key)
                and (
                    by_step[key].interface_id != old_steps[key].interface_id
                    or by_step[key].definition_digest != old_steps[key].definition_digest
                    or by_step[key].record_version != old_steps[key].record_version
                )
                for key in (edge.from_step_id, edge.to_step_id)
            ):
                raise match_error("invalid_graph_provenance", dependencyId=edge.dependency_id)
            dependencies.append(edge)
        scenario = row.model_copy(
            update={
                "steps": kept,
                "dependencies": dependencies,
                "inputs": [value for value in row.inputs if value.step_id not in removed],
                "target_step_id": None if row.target_step_id in removed else row.target_step_id,
                "business_reviews": [
                    review for review in row.business_reviews if review.step_id not in removed
                ],
            }
        )
        removed_steps.setdefault(row.scenario_id, set()).update(removed)
        removed_steps[row.scenario_id].difference_update(by_step)
        removed_edges.setdefault(row.scenario_id, set()).update(
            old_edges.keys() - {edge.dependency_id for edge in dependencies}
        )
        removed_edges[row.scenario_id].difference_update(
            edge.dependency_id for edge in dependencies
        )
        scenarios.append(scenario)
    for key in prior.keys() - {row.scenario_id for row in scenarios}:
        removed_steps.setdefault(key, set()).update(step.step_id for step in prior[key].steps)
        removed_edges.setdefault(key, set()).update(
            edge.dependency_id for edge in prior[key].dependencies
        )
        state_gaps = [issue for issue in unresolved.get(key, []) if issue.code in STATE_GAP_CODES]
        if state_gaps:
            unresolved[key] = state_gaps
        else:
            unresolved.pop(key, None)
    graph = DependencyGraph(scenarios=scenarios)
    validation, plans = compile_graph(graph, definitions, unresolved)
    if any(item.status == "invalid" for item in validation.scenarios):
        raise match_error(
            "invalid_dependency_graph", validation=validation.model_dump(by_alias=True)
        )
    return selection.model_copy(
        update={
            "graph": graph,
            "validation": validation,
            "plans": plans,
            "unresolved": unresolved,
            "removed_steps": {
                key: sorted(values) for key, values in removed_steps.items() if values
            },
            "removed_dependencies": {
                key: sorted(values) for key, values in removed_edges.items() if values
            },
        }
    )


def validate_provenance(
    record: GraphProvenance, content: dict[str, Any], previous: dict[str, Any] | None
) -> None:
    if (record.source == "automatic" and content != previous) or (
        record.source == "manual" and record.evidence_refs
    ):
        raise match_error("invalid_graph_provenance")
