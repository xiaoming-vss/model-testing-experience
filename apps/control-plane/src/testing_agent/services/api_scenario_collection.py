"""Preview and import one compiled scene from the exact adopted configuration."""

# transaction-bound: receipt, collection and ordered cases commit together.

import json
from asyncio import sleep
from typing import Any

from sqlalchemy.exc import IntegrityError, OperationalError

from testing_agent.core.errors import ErrApiCollectionNameAlreadyUse, ErrNotFound
from testing_agent.core.sid import new_id
from testing_agent.domain.api_dependency_graph import CAPABILITY, STATE_GAP_CODES
from testing_agent.domain.api_interface_config import InterfaceConfigSelection
from testing_agent.models.api_case import ApiCase
from testing_agent.models.api_collection import ApiCollection
from testing_agent.models.generation_candidates import AiGenerationCandidate
from testing_agent.repositories.api_collection import ApiCollectionRepository
from testing_agent.repositories.api_interface_config import configuration_adoption
from testing_agent.repositories.generation_candidate_storage import lock_stage_content
from testing_agent.schemas.api_dependency_graph import (
    GraphValidation,
    ScenarioCollectionImport,
    ScenarioCollectionItem,
    ScenarioCollectionPreview,
    ScenarioCollectionReceipt,
    ScenarioCollectionSource,
    ScenarioRequest,
    ScenarioValidation,
)
from testing_agent.services.api_collection import is_api_collection_name_conflict
from testing_agent.services.api_import_entities import (
    add_api_rules,
    apply_api_case,
    normalize_api_case,
)
from testing_agent.services.api_interface_config import ApiInterfaceConfig
from testing_agent.services.api_interface_match import match_error


async def adopted_configuration(
    config: ApiInterfaceConfig, source: ScenarioCollectionSource
) -> AiGenerationCandidate:
    await config.project_id()
    scoped = await config.scope()
    if source.require_current:
        slot = (
            await lock_stage_content(config.session, chain_id=scoped[0], stage_id=scoped[1])
            if scoped
            else None
        )
        if (
            slot is None
            or slot.source_candidate_id != source.candidate_id
            or slot.content_token != source.content_token
        ):
            raise match_error("concurrent_change", conflict=True)
    if scoped is None:
        raise ErrNotFound()
    adopted = await configuration_adoption(
        config.session,
        chain_id=scoped[0],
        stage_id=scoped[1],
        candidate_id=source.candidate_id,
        content_token=source.content_token,
    )
    if adopted is None or adopted[1].disposition != "available" or not adopted[1].frozen_at:
        raise ErrNotFound()
    return adopted[1]


async def preview_scenario_collection(
    config: ApiInterfaceConfig, source: ScenarioCollectionSource
) -> ScenarioCollectionPreview:
    adopted = await adopted_configuration(config, source)
    selection = InterfaceConfigSelection.model_validate_json(adopted.content)
    return build_preview(source, selection)


def build_preview(
    source: ScenarioCollectionSource, selection: InterfaceConfigSelection
) -> ScenarioCollectionPreview:
    scenario = (
        next(
            (row for row in selection.graph.scenarios if row.scenario_id == source.scenario_id),
            None,
        )
        if selection.graph
        else None
    )
    if scenario is None:
        raise ErrNotFound()
    items = selection.plans.get(scenario.scenario_id)
    if items:
        # A previously frozen plan could have omitted unlinked state gaps from its validation.
        unlinked = [
            issue
            for issue in selection.unresolved.get(scenario.scenario_id, [])
            if issue.code in STATE_GAP_CODES
            and (issue.step_id is None or issue.constraint_id is None)
        ]
        if unlinked:
            checked = ScenarioValidation(
                scenario_id=scenario.scenario_id, status="incomplete", gaps=unlinked
            )
            others = selection.validation.scenarios if selection.validation else []
            validation = GraphValidation(
                scenarios=[
                    checked,
                    *(row for row in others if row.scenario_id != scenario.scenario_id),
                ]
            )
            raise match_error(
                "scenario_incomplete",
                conflict=True,
                validation=validation.model_dump(by_alias=True),
            )
    if not items:
        raise match_error(
            "scenario_incomplete",
            conflict=True,
            validation=(
                selection.validation.model_dump(by_alias=True) if selection.validation else None
            ),
        )
    return ScenarioCollectionPreview(
        candidate_id=source.candidate_id,
        content_token=source.content_token,
        scenario_id=source.scenario_id,
        title=scenario.title,
        inputs=scenario.inputs,
        items=[item.model_copy(update={"request": preview_request(item)}) for item in items],
    )


def preview_request(item: ScenarioCollectionItem) -> ScenarioRequest:
    request = item.request.model_copy(deep=True)
    for binding in item.bindings:
        location, *path = binding.target
        placeholder = "{{" + binding.name + "}}"
        if location == "path":
            request.url = request.url.replace("{" + path[0] + "}", placeholder)
        elif location in {"query", "header"}:
            (request.headers if location == "header" else request.query)[path[0]] = placeholder
        elif not path:
            request.body = placeholder
        else:
            obj: Any = request.body
            for name in path[:-1]:
                obj = obj.setdefault(name, {})
            obj[path[-1]] = placeholder
    return request


async def import_scenario_collection(
    config: ApiInterfaceConfig, source: ScenarioCollectionImport
) -> ScenarioCollectionReceipt:
    for delay in (0.025, 0.05):
        try:
            return await _import_scenario_collection_once(config, source)
        except OperationalError as exc:
            code = (getattr(exc.orig, "args", ()) or (None,))[0]
            if exc.connection_invalidated or code != 1213:
                raise
        # The write transaction has rolled back. Reauthorize and reread the locked receipt.
        await sleep(delay)
    return await _import_scenario_collection_once(config, source)


async def _import_scenario_collection_once(
    config: ApiInterfaceConfig, source: ScenarioCollectionImport
) -> ScenarioCollectionReceipt:
    async with config.match.transaction("write") as parent:
        signature, replay = await config.match.get_receipt(
            source,
            "interface-config-scenario-import",
            source.candidate_id,
            conflict_reason="request_reused",
        )
        if replay is not None:
            return ScenarioCollectionReceipt.model_validate(replay)
        adopted = await adopted_configuration(config, source)
        selection = InterfaceConfigSelection.model_validate_json(adopted.content)
        preview = build_preview(source, selection)
        collection = ApiCollection(
            collection_id=new_id(),
            project_id=parent.project_id,
            requirement_id=config.requirement_id,
            name=source.name,
            description=preview.title[:512],
        )
        repository = ApiCollectionRepository(config.session)
        repository.add(collection)
        try:
            await repository.flush()
        except IntegrityError as exc:
            if is_api_collection_name_conflict(exc):
                raise ErrApiCollectionNameAlreadyUse() from exc
            raise
        plan = []
        for index, (item, shown) in enumerate(
            zip(selection.plans[source.scenario_id], preview.items, strict=True)
        ):
            case = ApiCase(case_id=new_id(), collection_id=collection.collection_id)
            normalized = import_item(shown, index, item.request.url)
            apply_api_case(case, normalized)
            repository.add(case)
            await repository.flush()
            add_api_rules(repository, case.case_id, normalized)
            plan.append({**item.model_dump(mode="json", by_alias=True), "caseId": case.case_id})
        collection.scenario_plan_json = {
            "schemaVersion": CAPABILITY,
            "candidateId": source.candidate_id,
            "contentToken": source.content_token,
            "snapshotId": adopted.snapshot_id,
            "scenarioId": source.scenario_id,
            "items": plan,
        }
        result = ScenarioCollectionReceipt(
            collection_id=collection.collection_id, imported_case_count=len(plan), replayed=False
        )
        config.match.record_receipt(source, signature, result.model_dump(by_alias=True))
        return result


def import_item(item: ScenarioCollectionItem, index: int, original_url: str) -> dict[str, Any]:
    request = item.request
    return normalize_api_case(
        {
            "name": item.name,
            "description": f"依赖场景步骤 {item.step_id}",
            "orderNo": index,
            "method": request.method,
            "urlTemplate": request.url if len(request.url) <= 1024 else original_url,
            "headers": request.headers,
            "query": request.query,
            "bodyType": request.body_type,
            "bodyJson": request.body if isinstance(request.body, (dict, list)) else None,
            "extractRules": [rule.model_dump(by_alias=True) for rule in item.extract_rules],
            "assertRules": [
                {
                    **rule.model_dump(by_alias=True),
                    "name": f"{order + 1}. {rule.name}"[:120],
                    "expectedValue": json.dumps(rule.expected_value, ensure_ascii=False)
                    if rule.comparator == "json_eq"
                    else rule.expected_value,
                }
                for order, rule in enumerate(item.assert_rules)
            ],
        },
        index,
    )
