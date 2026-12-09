"""Project verified match evidence into editable scenario steps and dependencies."""

import re
from typing import Any

from testing_agent.domain.api_dependency_graph import (
    BUSINESS_PRECONDITION,
    STATE_GAP_CODES,
    compatible_binding_type,
    request_fields,
    response_type,
    target_parts,
)
from testing_agent.domain.api_interface_config import InterfaceConfigSelection
from testing_agent.domain.api_interface_match import digest
from testing_agent.schemas.api_dependency_graph import (
    MAX_POINTER_LENGTH,
    DependencyGraph,
    GraphBinding,
    GraphCondition,
    GraphDependency,
    GraphScenario,
    GraphStep,
    ScenarioGap,
)


def project_match_graph(
    base: InterfaceConfigSelection,
    result: dict[str, Any],
    frozen: dict[str, Any],
    valid: set[str],
    definitions: dict[str, dict[str, Any]],
    matches: dict[str, set[str]],
) -> tuple[DependencyGraph, dict[str, list[ScenarioGap]]]:
    """Project the actions onto steps; ``matches`` is the caller's support projection."""
    material_key = frozen["materialRef"].get("snapshotId") or digest(frozen["materialRef"])
    previous = {row.scenario_id: row for row in base.graph.scenarios} if base.graph else {}
    scenarios = []
    unresolved = dict(base.unresolved)
    by_action = {match["actionId"]: match["unresolved"] for match in result["actionMatches"]}
    for row in result["scenarios"]:
        scenario_id = row["scenarioId"]
        prior = previous.pop(scenario_id, None)
        skipped_steps = set(base.removed_steps.get(scenario_id, []))
        skipped_edges = set(base.removed_dependencies.get(scenario_id, []))
        steps = {step.step_id: step for step in prior.steps} if prior else {}
        edges = {edge.dependency_id: edge for edge in prior.dependencies} if prior else {}
        actions = sorted(row["actions"], key=lambda action: action["order"])
        precondition_owners = {
            rule["constraintId"]: action["actionId"]
            for action in actions
            for rule in action["preconditions"]
        }
        runtime_scopes = {
            (edge["toActionId"], edge["constraintId"])
            for edge in row["dependencies"]
            if edge["kind"] == "state" and edge.get("constraintId")
        }
        frozen_gaps = base.unresolved.get(scenario_id, [])
        frozen_state_scopes = {
            (gap.step_id, gap.constraint_id)
            for gap in frozen_gaps
            if gap.code in STATE_GAP_CODES and gap.constraint_id is not None
        }
        gaps: list[ScenarioGap] = []
        reported = [
            *row["unresolved"],
            *(gap for gap in result.get("coverageGaps", []) if gap["scenarioId"] == scenario_id),
            *(
                {**gap, "actionId": action["actionId"]}
                for action in actions
                for gap in by_action[action["actionId"]]
            ),
        ]
        for issue in reported:
            constraint_id = issue.get("constraintId")
            step_id = issue.get("actionId") or precondition_owners.get(constraint_id)
            if step_id not in skipped_steps or (
                issue["code"] in STATE_GAP_CODES and (step_id, constraint_id) in frozen_state_scopes
            ):
                gaps.append(
                    ScenarioGap(
                        code=issue["code"],
                        detail=issue["detail"],
                        step_id=step_id,
                        constraint_id=constraint_id,
                    )
                )
        runtime_scopes.update(
            (gap.step_id, gap.constraint_id)
            for gap in gaps
            if gap.code in STATE_GAP_CODES and gap.constraint_id is not None
        )
        known_state_scopes = frozen_state_scopes | runtime_scopes
        # A removed scenario can still carry state obligations in the frozen matching base.
        gaps.extend(frozen_gaps)
        for action in actions:
            step_id = action["actionId"]
            for rule in action["preconditions"]:
                scope = (step_id, rule["constraintId"])
                if step_id in skipped_steps and scope not in frozen_state_scopes:
                    continue
                requires_runtime = (
                    scope in runtime_scopes or rule.get("verificationMode") != "external_fact"
                )
                if rule["basisStatus"] == "inferred" and (
                    not requires_runtime or scope not in known_state_scopes
                ):
                    continue
                gaps.append(
                    ScenarioGap(
                        code=BUSINESS_PRECONDITION,
                        detail=rule["text"],
                        step_id=step_id,
                        constraint_id=rule["constraintId"],
                        verification_mode="runtime_state" if requires_runtime else "external_fact",
                    )
                )
            if step_id in skipped_steps:
                continue
            candidates = matches[step_id] & valid
            if step_id in steps:
                if candidates and steps[step_id].interface_id not in candidates:
                    gaps.append(
                        ScenarioGap(
                            code="match_conflict",
                            detail="新匹配和已保存步骤不一致",
                            step_id=step_id,
                        )
                    )
                continue
            if len(candidates) != 1:
                if action["required"]:
                    gaps.append(
                        ScenarioGap(
                            code="ambiguous_interface" if candidates else "missing_interface",
                            detail=f"请为动作选择接口：{action['verb']} {action['object']}",
                            step_id=step_id,
                        )
                    )
                continue
            definition = definitions[next(iter(candidates))]
            steps[step_id] = GraphStep(
                step_id=step_id,
                interface_id=definition["interfaceId"],
                record_version=definition["recordVersion"],
                definition_digest=definition["definitionDigest"],
                source="automatic",
                evidence_refs=[
                    *[f"material:{material_key}:{key}" for key in action["sourceBlockIds"]],
                    f"interface:{definition['interfaceId']}:{definition['definitionDigest']}",
                ],
            )
        used_targets = {
            (edge.to_step_id, target_parts(edge.binding.to_pointer))
            for edge in edges.values()
            if edge.binding
        }
        if prior:
            used_targets.update(
                (value.step_id, target_parts(value.to_pointer)) for value in prior.inputs
            )
        for relation in row["dependencies"]:
            start, end = relation["fromActionId"], relation["toActionId"]
            if start not in steps or end not in steps:
                continue
            if not set(relation["sourceBlockIds"]) <= set(row["sourceBlockIds"]):
                gaps.append(
                    ScenarioGap(
                        code="unverified_dependency", detail="依赖证据不在场景范围", step_id=end
                    )
                )
                continue
            if any(
                edge.from_step_id == start
                and edge.to_step_id == end
                and edge.source == "manual"
                and edge.kind == relation["kind"]
                for edge in edges.values()
            ):
                continue
            source, target = (
                definitions.get(steps[start].interface_id),
                definitions.get(steps[end].interface_id),
            )
            proposed = relation.get("binding") or {}
            edge_key = [start, end, relation["kind"], proposed]
            if relation.get("constraintId"):
                edge_key.append(relation["constraintId"])
            edge_id = "match-" + digest(edge_key)[:32]
            if edge_id in edges or edge_id in skipped_edges:
                continue
            binding = None
            condition = None
            if relation["kind"] == "data" and source and target:
                origin = proposed.get("fromPointer", "")
                destination = proposed.get("toPointer", "")
                if len(origin) <= MAX_POINTER_LENGTH and len(destination) <= MAX_POINTER_LENGTH:
                    parts = target_parts(destination)
                    kind = request_fields(target, {parts}).get(parts, ("", False))[0]
                    key = (end, parts)
                    if (
                        compatible_binding_type(response_type(source, origin), kind, parts)
                        and key not in used_targets
                    ):
                        binding = GraphBinding(from_pointer=origin, to_pointer=destination)
                        used_targets.add(key)
            elif relation["kind"] == "state" and source:
                action = next(action for action in actions if action["actionId"] == start)
                transition = action.get("stateTransition") or {}
                value = transition.get("to")
                pointer = proposed.get("fromPointer", "")
                if (
                    value
                    and len(pointer) <= MAX_POINTER_LENGTH
                    and response_type(source, pointer) == "string"
                    and any(
                        item["evidenceId"] in transition.get("evidenceIds", [])
                        and item["sourceBlockId"] in relation["sourceBlockIds"]
                        and re.search(
                            rf"(?<![A-Za-z0-9_]){re.escape(value)}(?![A-Za-z0-9_])",
                            item["quote"],
                        )
                        for item in result["evidence"]
                    )
                ):
                    condition = GraphCondition(
                        pointer=pointer, equals=value, constraint_id=relation.get("constraintId")
                    )
            edges[edge_id] = GraphDependency(
                dependency_id=edge_id,
                from_step_id=start,
                to_step_id=end,
                kind=relation["kind"],
                source="automatic",
                evidence_refs=[
                    f"material:{material_key}:{key}" for key in relation["sourceBlockIds"]
                ],
                binding=binding,
                condition=condition,
            )
        target_id = actions[-1]["actionId"]
        scenarios.append(
            GraphScenario(
                scenario_id=scenario_id,
                title=prior.title if prior else row["title"],
                target_step_id=prior.target_step_id
                if prior
                else target_id
                if target_id in steps
                else None,
                steps=list(steps.values()),
                dependencies=list(edges.values()),
                inputs=prior.inputs if prior else [],
                business_reviews=prior.business_reviews if prior else [],
            )
        )
        scoped_gaps: dict[tuple[str, str | None, str | None, str | None], ScenarioGap] = {}
        for gap in gaps:
            gap_key = (
                gap.code,
                gap.step_id,
                gap.constraint_id,
                gap.detail if gap.code in STATE_GAP_CODES and gap.constraint_id is None else None,
            )
            if gap.code == BUSINESS_PRECONDITION:
                previous_gap = scoped_gaps.get(gap_key)
                if gap.verification_mode is None:
                    gap = gap.model_copy(update={"verification_mode": "runtime_state"})
                elif (
                    gap.verification_mode == "external_fact"
                    and previous_gap is not None
                    and previous_gap.verification_mode == "runtime_state"
                ):
                    continue
            scoped_gaps[gap_key] = gap
        unresolved[scenario_id] = list(scoped_gaps.values())
    return DependencyGraph(scenarios=[*scenarios, *previous.values()]), unresolved
