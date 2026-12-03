from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from testing_agent.core.config import Settings, get_settings
from testing_agent.core.errors import (
    AppError,
    ErrBadRequest,
    ErrFunctionTestCaseImportInvalid,
    ErrNotFound,
    ErrResourceBindingInvalid,
    ErrResourceBindingNotFound,
    ErrZentaoRemoteResourceUnavailable,
    dynamic_error,
)
from testing_agent.domain.function_case_export import FunctionCaseExportReference
from testing_agent.domain.integration_execution import digest
from testing_agent.models.project import Project
from testing_agent.models.resource_binding import ResourceBinding
from testing_agent.repositories.function_test_case import FunctionTestCaseRepository
from testing_agent.schemas.function_test_case import (
    CasePushReconcileRequest,
    ImportFunctionCasesToZentaoRequest,
    ImportProjectCasesToZentaoRequest,
)
from testing_agent.services.function_case_access import FunctionCaseAccess
from testing_agent.services.function_case_push_flow import (
    CasePushScope,
    FunctionCasePushFlow,
    export_payload,
)
from testing_agent.services.import_payload import (
    parse_import_payload,
)
from testing_agent.services.integration_connection import IntegrationConnectionService
from testing_agent.services.project_access import require_project_id
from testing_agent.services.zentao_case_gateway import ZentaoCaseGateway, open_case_gateway
from testing_agent.services.zentao_mcp import ZentaoMcpAccess, ZentaoMcpConnection
from testing_agent.services.zentao_mcp_cases import ZentaoMcpCases
from testing_agent.services.zentao_resource import parse_zentao_remote_id


@dataclass(slots=True)
class ZentaoFunctionCaseImportTarget:
    connection: ZentaoMcpConnection
    product_id: int
    module_id: int
    remote_project_id: int
    remote_execution_id: int
    remote_story_id: int


class FunctionCaseExporter:
    def __init__(
        self,
        repository: FunctionTestCaseRepository,
        integration_connection_service: IntegrationConnectionService | None = None,
        zentao_resource_client: ZentaoMcpCases | None = None,
        *,
        zentao_access: ZentaoMcpAccess | None = None,
        settings: Settings | None = None,
        push_flow: FunctionCasePushFlow | None = None,
        gateway_factory=open_case_gateway,
    ) -> None:
        self.repository = repository
        self.access = FunctionCaseAccess(repository)
        self.integration_connection_service = integration_connection_service
        self.zentao_resource_client = zentao_resource_client
        self.zentao_access = zentao_access
        self.settings = settings or get_settings()
        self.push_flow = push_flow
        self.gateway_factory = gateway_factory

    def workflow(self) -> FunctionCasePushFlow:
        if self.push_flow is None:
            if self.integration_connection_service is None:
                raise ErrZentaoRemoteResourceUnavailable()
            self.push_flow = FunctionCasePushFlow(
                self.repository,
                self.integration_connection_service.credentials,
                self.settings,
            )
        return self.push_flow

    @staticmethod
    def scope(
        suite_id: str,
        requirement_id: str,
        sprint_id: str,
        project_id: str,
        target: ZentaoFunctionCaseImportTarget,
    ) -> CasePushScope:
        return CasePushScope(
            project_id,
            suite_id,
            requirement_id,
            sprint_id,
            target.connection,
            FunctionCaseExporter.target_snapshot(target),
        )

    @staticmethod
    def project_scope(project_id: str, target: ZentaoFunctionCaseImportTarget) -> CasePushScope:
        """Cross-suite batch scope: authority and content are re-checked per case."""
        return CasePushScope(
            project_id,
            None,
            "",
            "",
            target.connection,
            FunctionCaseExporter.target_snapshot(target),
        )

    @staticmethod
    def target_snapshot(target: ZentaoFunctionCaseImportTarget) -> dict[str, int]:
        return {
            "productID": target.product_id,
            "project": target.remote_project_id,
            "execution": target.remote_execution_id,
            "story": target.remote_story_id,
            "module": target.module_id,
        }

    async def prepare_suite(
        self,
        user_id: str,
        suite_id: str,
        request: ImportFunctionCasesToZentaoRequest,
        *,
        preview: bool = False,
    ) -> tuple[CasePushScope, dict[str, dict[str, Any]]]:
        suite, requirement, sprint, project = await self.access.get_accessible_suite_context(
            user_id, suite_id, action="execute"
        )
        cases = await self.resolve_cases_for_zentao_import(suite.suite_id, request.case_ids)
        fingerprint = digest(
            {
                "suiteId": suite_id,
                "request": request.model_dump(mode="json", exclude={"request_id"}),
            }
        )
        selected = (
            await self.workflow().frozen_selection(user_id, request.request_id, fingerprint)
            if not preview
            else None
        )
        if selected is not None:
            cases = [case for case in cases if case.case_id in selected]
        if not cases:
            raise dynamic_error(ErrFunctionTestCaseImportInvalid, "测试集下没有可导入用例")
        target = await self.resolve_zentao_import_target(
            user_id,
            project,
            request.execution_id,
            request.story_id,
            request.product_id,
            request.module_id,
        )
        scope = self.scope(
            suite_id, requirement.requirement_id, sprint.sprint_id, project.project_id, target
        )
        if preview:
            return scope, {case.case_id: {"title": case.title} for case in cases}
        return scope, await self.prepare_manifest(scope, [case.case_id for case in cases])

    async def prepare_project(
        self,
        user_id: str,
        project_id: str,
        request: ImportProjectCasesToZentaoRequest,
        *,
        preview: bool = False,
    ) -> tuple[CasePushScope, dict[str, dict[str, Any]]]:
        project = await require_project_id(self.repository.session, user_id, project_id, "execute")
        cases = await self.resolve_cases_for_project_import(project_id, request.case_ids)
        fingerprint = digest(
            {
                "projectId": project_id,
                "request": request.model_dump(mode="json", exclude={"request_id"}),
            }
        )
        selected = (
            await self.workflow().frozen_selection(user_id, request.request_id, fingerprint)
            if not preview
            else None
        )
        if selected is not None:
            cases = [case for case in cases if case.case_id in selected]
        if not cases:
            raise dynamic_error(ErrFunctionTestCaseImportInvalid, "所选用例已不在当前项目中")
        target = await self.resolve_zentao_import_target(
            user_id,
            project,
            request.execution_id,
            request.story_id,
            request.product_id,
            request.module_id,
        )
        scope = self.project_scope(project_id, target)
        if preview:
            return scope, {case.case_id: {"title": case.title} for case in cases}
        return scope, await self.prepare_manifest(
            scope,
            [case.case_id for case in cases],
            suite_by_case={case.case_id: case.suite_id for case in cases},
        )

    async def load_payload_batch(
        self, scope: CasePushScope, case_ids: list[str]
    ) -> dict[str, dict[str, Any] | AppError]:
        cases = await self.repository.list_cases_by_ids(case_ids)
        by_id = {case.case_id: case for case in cases}
        payloads: dict[str, dict[str, Any] | AppError] = {}
        for case_id in case_ids:
            try:
                case = by_id.get(case_id)
                if case is None:
                    raise ErrNotFound()
                if scope.suite_id is not None and case.suite_id != scope.suite_id:
                    raise dynamic_error(
                        ErrFunctionTestCaseImportInvalid, f"用例不属于当前测试集: {case_id}"
                    )
                payloads[case_id] = export_payload(case, scope.target)
            except AppError as exc:
                payloads[case_id] = exc
        return payloads

    async def prepare_manifest(
        self,
        scope: CasePushScope,
        case_ids: list[str],
        *,
        order_offset: int = 0,
        suite_by_case: dict[str, str] | None = None,
    ) -> dict[str, dict[str, str]]:
        """Validate the entire selection before admitting any remote write; retain digests only."""
        entries = {}
        for offset in range(0, len(case_ids), 500):
            payloads = await self.load_payload_batch(scope, case_ids[offset : offset + 500])
            for index, (case_id, body) in enumerate(payloads.items()):
                if isinstance(body, AppError):
                    raise body
                entries[case_id] = {
                    "suiteId": (suite_by_case or {}).get(case_id, scope.suite_id or ""),
                    "digest": digest(body),
                    "order": str(order_offset + offset + index),
                }
            del payloads
        return entries

    async def import_to_zentao(self, user_id: str, suite_id: str, payload: Any) -> dict:
        try:
            request = (
                ImportFunctionCasesToZentaoRequest.model_validate(parse_import_payload(payload))
                if not isinstance(payload, ImportFunctionCasesToZentaoRequest)
                else payload
            )
        except ValidationError as exc:
            raise ErrBadRequest() from exc
        scope, entries = await self.prepare_suite(user_id, suite_id, request)
        fingerprint = digest(
            {
                "suiteId": suite_id,
                "request": request.model_dump(mode="json", exclude={"request_id"}),
            }
        )
        manifest = await self.workflow().admit(
            user_id,
            scope,
            request.request_id,
            fingerprint,
            entries,
        )
        async with self.gateway_factory(scope.connection) as gateway:
            return await self.push_batch(user_id, scope, request, gateway, manifest, fingerprint)

    async def import_project_to_zentao(self, user_id: str, project_id: str, payload: Any) -> dict:
        try:
            request = (
                ImportProjectCasesToZentaoRequest.model_validate(parse_import_payload(payload))
                if not isinstance(payload, ImportProjectCasesToZentaoRequest)
                else payload
            )
        except ValidationError as exc:
            raise ErrBadRequest() from exc
        scope, entries = await self.prepare_project(user_id, project_id, request)
        fingerprint = digest(
            {
                "projectId": project_id,
                "request": request.model_dump(mode="json", exclude={"request_id"}),
            }
        )
        manifest = await self.workflow().admit(
            user_id,
            scope,
            request.request_id,
            fingerprint,
            entries,
        )
        async with self.gateway_factory(scope.connection) as gateway:
            return await self.push_batch(user_id, scope, request, gateway, manifest, fingerprint)

    async def preview_suite(
        self, user_id: str, suite_id: str, request: ImportFunctionCasesToZentaoRequest
    ) -> dict:
        scope, payloads = await self.prepare_suite(user_id, suite_id, request, preview=True)
        await self.repository.session.rollback()
        async with self.gateway_factory(scope.connection) as gateway:
            return await self.workflow().preview(user_id, scope, gateway, payloads)

    async def preview_project(
        self, user_id: str, project_id: str, request: ImportProjectCasesToZentaoRequest
    ) -> dict:
        scope, payloads = await self.prepare_project(user_id, project_id, request, preview=True)
        await self.repository.session.rollback()
        async with self.gateway_factory(scope.connection) as gateway:
            return await self.workflow().preview(user_id, scope, gateway, payloads)

    async def push_batch(
        self,
        user_id: str,
        scope: CasePushScope,
        request: ImportFunctionCasesToZentaoRequest,
        gateway: ZentaoCaseGateway,
        manifest: dict[str, dict[str, str]],
        fingerprint: str,
    ) -> dict[str, Any]:
        items: list[dict[str, Any]] = []
        stopped = False
        selected = sorted(
            (
                key
                for key, entry in manifest.items()
                if scope.suite_id is None or entry["suiteId"] == scope.suite_id
            ),
            key=lambda key: int(manifest[key]["order"]),
        )
        payloads: dict[str, dict[str, Any] | AppError] = {}
        for index, case_id in enumerate(selected):
            if stopped:
                items.append(
                    {
                        "caseId": case_id,
                        "remoteCaseId": 0,
                        "status": "skipped",
                        "errorMessage": "前序用例未成功，未继续推送",
                    }
                )
                continue
            try:
                if index % 500 == 0:
                    payloads.clear()
                    payloads = await self.load_payload_batch(scope, selected[index : index + 500])
                if case_id not in payloads:
                    raise ErrNotFound()
                payload = payloads[case_id]
                if isinstance(payload, AppError):
                    raise payload
                result = await self.workflow().push_one(
                    user_id,
                    scope,
                    gateway,
                    case_id=case_id,
                    payload=payload,
                    request_id=request.request_id,
                    request_fingerprint=fingerprint,
                    choice=request.choices.get(case_id),
                    restore_confirmed=request.restore_confirmed,
                    expected_payload_digest=manifest[case_id]["digest"],
                )
            except AppError as exc:
                await self.repository.session.rollback()
                result = {
                    "caseId": case_id,
                    "remoteCaseId": 0,
                    "status": "failed",
                    "errorMessage": exc.message,
                    "errorCode": exc.code,
                }
            items.append(result)
            stopped = result["status"] != "success"
        count = sum(item["status"] == "success" for item in items)
        return {
            "suiteId": scope.suite_id or "",
            "productId": scope.target["productID"],
            "remoteProjectId": scope.target["project"],
            "remoteExecutionId": scope.target["execution"],
            "importedCaseCount": count,
            "status": "success"
            if count == len(items)
            else "partial_failure"
            if count
            else "failed",
            "items": items,
        }

    async def resolve_zentao_import_target(
        self,
        user_id: str,
        project: Project,
        remote_execution_id: int,
        remote_story_id: int,
        product_id: int,
        module_id: int,
    ) -> ZentaoFunctionCaseImportTarget:
        project_binding = await self.get_required_binding(
            "project",
            project.project_id,
            "请先绑定所属项目",
        )
        if (
            project_binding.provider != "zentao"
            or project_binding.remote_resource_type != "project"
        ):
            raise dynamic_error(ErrResourceBindingInvalid, "项目绑定不是有效的禅道绑定")

        try:
            remote_project_id = parse_zentao_remote_id(project_binding.remote_resource_id)
        except ValueError as exc:
            raise dynamic_error(ErrResourceBindingInvalid, str(exc)) from exc

        if self.integration_connection_service is None or self.zentao_resource_client is None:
            raise ErrZentaoRemoteResourceUnavailable()
        access = self.zentao_access or ZentaoMcpAccess(self.integration_connection_service)
        connection = await access.resolve(user_id, project.project_id, project_binding.instance_url)
        await self.zentao_resource_client.validate_target(
            connection,
            remote_project_id,
            remote_execution_id,
            remote_story_id,
            product_id,
        )
        return ZentaoFunctionCaseImportTarget(
            connection=connection,
            product_id=product_id,
            module_id=module_id,
            remote_project_id=remote_project_id,
            remote_execution_id=remote_execution_id,
            remote_story_id=remote_story_id,
        )

    @staticmethod
    def normalize_case_ids(case_ids: list[str]) -> list[str]:
        identifiers = []
        seen = set()
        for index, case_id in enumerate(case_ids):
            normalized = str(case_id or "").strip()
            if not normalized:
                raise dynamic_error(ErrFunctionTestCaseImportInvalid, f"caseIds[{index}] 不能为空")
            if normalized in seen:
                raise dynamic_error(
                    ErrFunctionTestCaseImportInvalid,
                    f"caseIds[{index}] 重复: {normalized}",
                )
            seen.add(normalized)
            identifiers.append(normalized)
        return identifiers

    async def resolve_cases_for_zentao_import(
        self,
        suite_id: str,
        case_ids: list[str],
    ) -> list[FunctionCaseExportReference]:
        if not case_ids:
            return await self.repository.export_references(suite_id)
        identifiers = self.normalize_case_ids(case_ids)
        by_id = {
            case.case_id: case
            for case in await self.repository.export_references(suite_id, identifiers)
        }
        result = []
        for identifier in identifiers:
            case = by_id.get(identifier)
            if case is None:
                raise ErrNotFound()
            if case.suite_id != suite_id:
                raise dynamic_error(
                    ErrFunctionTestCaseImportInvalid,
                    f"用例不属于当前测试集: {identifier}",
                )
            result.append(case)
        return result

    async def resolve_cases_for_project_import(
        self, project_id: str, case_ids: list[str]
    ) -> list[FunctionCaseExportReference]:
        """Resolve a cross-suite selection; authority is checked once at project level."""
        identifiers = self.normalize_case_ids(case_ids)
        by_id = {
            case.case_id: case
            for case in await self.repository.export_references_by_ids(identifiers)
        }
        suite_projects = await self.repository.suite_project_ids(
            sorted({case.suite_id for case in by_id.values()})
        )
        invalid = [
            identifier
            for identifier in identifiers
            if by_id.get(identifier) is None
            or suite_projects.get(by_id[identifier].suite_id) != project_id
        ]
        if invalid:
            raise dynamic_error(
                ErrFunctionTestCaseImportInvalid,
                f"所选用例已不在当前项目（{len(invalid)} 条），请刷新列表后重新选择",
            )
        return [by_id[identifier] for identifier in identifiers]

    async def get_required_binding(
        self,
        resource_type: str,
        resource_id: str,
        message: str,
    ) -> ResourceBinding:
        binding = await self.repository.get_active_binding(resource_type, resource_id)
        if binding is None:
            raise dynamic_error(ErrResourceBindingNotFound, message)
        return binding

    async def reconcile_operation(
        self,
        actor: str,
        suite_id: str,
        operation_id: str,
        body: CasePushReconcileRequest,
    ) -> dict[str, Any]:
        await self.access.get_accessible_suite(actor, suite_id, action="execute")
        operation = await self.workflow().journal_repository.operation(operation_id, lock=False)
        if operation is None:
            raise ErrNotFound()
        case = await self.repository.get_case(operation.case_id)
        if case is None or case.suite_id != suite_id:
            raise ErrNotFound()
        request = ImportFunctionCasesToZentaoRequest(
            productId=operation.target_json["productID"],
            executionId=operation.target_json["execution"],
            storyId=operation.target_json["story"],
            module_id=operation.payload_json["module"],
            case_ids=[operation.case_id],
        )
        scope, _ = await self.prepare_suite(actor, suite_id, request, preview=True)
        return await self._reconcile_scope(actor, scope, operation_id, body)

    async def reconcile_project_operation(
        self,
        actor: str,
        project_id: str,
        operation_id: str,
        body: CasePushReconcileRequest,
    ) -> dict[str, Any]:
        await require_project_id(self.repository.session, actor, project_id, "execute")
        operation = await self.workflow().journal_repository.operation(operation_id, lock=False)
        if operation is None or operation.project_id != project_id:
            raise ErrNotFound()
        case = await self.repository.get_case(operation.case_id)
        if case is None:
            raise ErrNotFound()
        request = ImportProjectCasesToZentaoRequest(
            productId=operation.target_json["productID"],
            executionId=operation.target_json["execution"],
            storyId=operation.target_json["story"],
            module_id=operation.payload_json["module"],
            caseIds=[operation.case_id],
        )
        scope, _ = await self.prepare_project(actor, project_id, request, preview=True)
        return await self._reconcile_scope(actor, scope, operation_id, body)

    async def _reconcile_scope(
        self,
        actor: str,
        scope: CasePushScope,
        operation_id: str,
        body: CasePushReconcileRequest,
    ) -> dict[str, Any]:
        await self.repository.session.rollback()
        async with self.gateway_factory(scope.connection) as gateway:
            if body.resolution == "not_applied":
                if not body.confirmed_not_applied:
                    raise AppError(400, "必须明确确认人工核对结论", 400)
                return await self.workflow().confirm_not_applied(
                    actor, scope, gateway, operation_id, body.reason
                )
            if body.remote_case_id is None:
                raise ErrBadRequest()
            return await self.workflow().reconcile(
                actor, scope, gateway, operation_id, body.remote_case_id
            )
