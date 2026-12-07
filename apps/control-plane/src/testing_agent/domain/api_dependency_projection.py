"""Project verified match evidence into editable scenario steps and dependencies."""

from typing import Any

from testing_agent.domain.api_dependency_graph import (
    compatible_type,
    request_fields,
    response_type,
    target_parts,
)
from testing_agent.domain.api_interface_config import (
    InterfaceConfigSelection,
    related_interfaces_by_action,
)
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
) -> tuple[DependencyGraph, dict[str, list[ScenarioGap]]]:
    matches, _ = related_interfaces_by_action(result, frozen["catalog"])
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
        gaps: list[ScenarioGap] = []
        reported = [
            *row["unresolved"],
            *(gap for gap in result.get("coverageGaps", []) if gap["scenarioId"] == scenario_id),
            *(gap for action in actions for gap in by_action[action["actionId"]]),
        ]
        gaps.extend(
            ScenarioGap(code=gap["code"], detail=gap["detail"], step_id=gap.get("actionId"))
            for gap in reported
            if gap.get("actionId") not in skipped_steps
        )
        if prior is not None:
            # Preserve the selected candidate's review choices on matching over the same graph.
            gaps.extend(base.unresolved.get(scenario_id, []))
        for action in actions:
            step_id = action["actionId"]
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
            edge_id = "match-" + digest([start, end, relation["kind"], proposed])[:32]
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
                        compatible_type(response_type(source, origin), kind)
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
                        and value in item["quote"]
                        for item in result["evidence"]
                    )
                ):
                    condition = GraphCondition(pointer=pointer, equals=value)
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
            )
        )
        unresolved[scenario_id] = list({(gap.code, gap.step_id): gap for gap in gaps}.values())
    return DependencyGraph(scenarios=[*scenarios, *previous.values()]), unresolved
