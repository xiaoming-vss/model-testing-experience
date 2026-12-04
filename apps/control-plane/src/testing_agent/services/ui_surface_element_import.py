"""Authorized application boundary for importing an adopted UI surface into the element library."""

# transaction-bound: current token, surface, repository and groups are checked together.

from dataclasses import asdict
from typing import Any

from testing_agent.core.errors import ErrBadRequest, dynamic_error
from testing_agent.domain.generation_content_hash import generation_content_hash
from testing_agent.domain.ui_generation_artifacts import validate_surface
from testing_agent.domain.ui_surface_element_plan import build_import_plan, select_plan
from testing_agent.repositories.generation_candidate_storage import (
    candidate_stage_scope,
    lock_stage_content,
    read_current_stage,
)
from testing_agent.repositories.generation_schema import candidate_schema_installed
from testing_agent.schemas.ui_element import (
    UiSurfaceElementImportRequest,
    UiSurfaceElementImportResult,
)
from testing_agent.services.generation_chain import GenerationChainService
from testing_agent.services.generation_source_errors import source_error
from testing_agent.services.ui_element import UiElementService


class UiSurfaceElementImport:
    """Own source-token checks and the element-library import transaction."""

    def __init__(self, chain: GenerationChainService, elements: UiElementService) -> None:
        self.chain = chain
        self.elements = elements
        self.session = chain.tasks.session

    async def run(
        self,
        *,
        requirement_id: str,
        request: UiSurfaceElementImportRequest,
        actor_id: str,
    ) -> UiSurfaceElementImportResult:
        await self.chain.scope(requirement_id, actor_id)
        self.chain.validate_stage("ui", "ui_surface")
        if not await candidate_schema_installed(self.session):
            raise dynamic_error(ErrBadRequest, "候选数据表尚未安装，请先完成数据库升级")
        scope = await candidate_stage_scope(
            self.session, requirement_id=requirement_id, kind="ui", stage="ui_surface"
        )
        if scope is None:
            raise source_error("pending_upstream")
        chain_id, stage_id, task = scope
        await self.chain.access.validate_task_scope(task)
        try:
            slot = (
                await read_current_stage(self.session, chain_id=chain_id, stage_id=stage_id)
                if request.dry_run
                else None
            )
            if request.dry_run:
                content = slot[0] if slot is not None else None
            else:
                content = await lock_stage_content(
                    self.session, chain_id=chain_id, stage_id=stage_id
                )
            source, surface = self._read_current(
                content, expected_token=request.expected_current_token
            )
            plan = select_plan(build_import_plan(surface), request.route_templates)
            available = {group.route_template for group in plan.groups} | {
                item.route_template for item in plan.skipped
            }
            if request.route_templates is not None:
                unknown = set(request.route_templates) - available
                if unknown:
                    raise dynamic_error(
                        ErrBadRequest,
                        "所选页面不在当前元素清单中",
                        {"routeTemplates": sorted(unknown)},
                    )
            repository_id = self._repository_id(source)
            result = await self.elements.import_elements(
                actor_id,
                repository_id,
                task.project_id,
                plan.groups,
                dry_run=request.dry_run,
            )
            payload: dict[str, Any] = asdict(result)
            payload["dry_run"] = request.dry_run
            payload["repository"] = {
                "software_repository_id": result.software_repository_id,
                "name": result.repository_name,
            }
            payload["skipped_items"] = [asdict(item) for item in plan.skipped]
            payload["groups"] = [asdict(group) for group in result.groups]
            payload["totals"] = {
                "total": result.create + result.existing + len(plan.skipped),
                "create": result.create,
                "existing": result.existing,
                "skipped": len(plan.skipped),
                "verified": result.verified,
                "pending": result.pending,
            }
            response = UiSurfaceElementImportResult.model_validate(payload)
            if not request.dry_run:
                await self.session.commit()
            else:
                await self.session.rollback()
            return response
        except Exception:
            await self.session.rollback()
            raise

    def _read_current(self, slot: Any, *, expected_token: str) -> tuple[dict[str, Any], Any]:
        if slot is None:
            raise source_error("pending_upstream")
        if slot.content_token != expected_token:
            raise source_error("concurrent_change")
        if slot.invalidated_at is not None:
            raise source_error("source_stale")
        if (
            slot.content is None
            or slot.format is None
            or not isinstance(slot.source_snapshot_json, dict)
        ):
            raise source_error("source_unknown")
        if slot.content_hash:
            try:
                actual = generation_content_hash(slot.content, slot.format)
            except (TypeError, ValueError):
                raise source_error("source_unknown") from None
            if actual != slot.content_hash:
                raise source_error("source_stale")
        snapshot = slot.source_snapshot_json
        source = snapshot.get("source")
        if not isinstance(source, dict):
            raise source_error("source_unknown")
        cases = source.get("functionalCases")
        if not isinstance(cases, list) or not cases:
            raise source_error("source_unknown")
        try:
            surface = validate_surface(slot.content, cases)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise dynamic_error(
                ErrBadRequest,
                "当前 UI 元素盘点不符合 ui_test_surface/1.0，无法导入",
                {"reason": "source_unknown"},
            ) from exc
        return source, surface

    def _repository_id(self, source: dict[str, Any]) -> str:
        bindings = source.get("bindings")
        if (
            not isinstance(bindings, list)
            or len(bindings) != 1
            or not isinstance(bindings[0], dict)
        ):
            raise source_error("source_unknown")
        binding = bindings[0]
        source_repository = source.get("sourceRepository")
        if (
            isinstance(source_repository, dict)
            and binding.get("repositoryId")
            and source_repository.get("repositoryId")
            and binding["repositoryId"] != source_repository["repositoryId"]
        ):
            raise source_error("source_unknown")
        repository_id = str(binding.get("softwareRepositoryId") or binding.get("bindingId") or "")
        if not repository_id:
            raise source_error("source_unknown")
        return repository_id
