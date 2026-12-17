from __future__ import annotations

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse

from testing_agent.core.config import Settings, get_settings
from testing_agent.core.errors import (
    AppError,
    ErrBadRequest,
    ErrUnauthorized,
    app_error_payload,
    success_payload,
    validation_error_detail,
)
from testing_agent.core.http_diagnostics import RequestDiagnosticsMiddleware
from testing_agent.core.import_http import ImportEnvelopeMiddleware
from testing_agent.core.tracing import TraceMiddleware
from testing_agent.modules.api_testing.routers.api_case import router as api_case_router
from testing_agent.modules.api_testing.routers.api_runs import router as api_runs_router
from testing_agent.modules.api_testing.routers.api_tests import router as api_tests_router
from testing_agent.modules.assets.routers.api_assets import router as api_assets_router
from testing_agent.modules.assets.routers.files import router as files_router
from testing_agent.modules.assets.routers.function_tests import router as function_tests_router
from testing_agent.modules.assets.routers.test_data import router as test_data_router
from testing_agent.modules.connections.routers.gitlab_integrations import (
    router as gitlab_integrations_router,
)
from testing_agent.modules.connections.routers.llm_integrations import (
    router as llm_integrations_router,
)
from testing_agent.modules.connections.routers.resource_bindings import (
    router as resource_bindings_router,
)
from testing_agent.modules.connections.routers.shared_services import (
    router as shared_services_router,
)
from testing_agent.modules.execution.routers.case_visualization import (
    router as case_visualization_router,
)
from testing_agent.modules.execution.routers.test_debug_stream import (
    router as test_debug_stream_router,
)
from testing_agent.modules.execution.routers.test_orders import router as test_orders_router
from testing_agent.modules.execution.routers.test_run_availability import (
    router as test_run_availability_router,
)
from testing_agent.modules.execution.routers.test_run_events import router as test_run_events_router
from testing_agent.modules.generation.routers.code_risk_analysis_tasks import (
    router as code_risk_analysis_tasks_router,
)
from testing_agent.modules.generation.routers.repository_profile_tasks import (
    router as repository_profile_tasks_router,
)
from testing_agent.modules.generation.routers.requirement_analysis_runs import (
    router as requirement_analysis_runs_router,
)
from testing_agent.modules.identity.routers.admin_users import router as admin_users_router
from testing_agent.modules.identity.routers.agent import router as agent_router
from testing_agent.modules.identity.routers.auth import router as auth_router
from testing_agent.modules.identity.routers.ldap_settings import router as ldap_settings_router
from testing_agent.modules.integration.routers.bugs import router as bugs_router
from testing_agent.modules.integration.routers.zentao_integrations import (
    router as zentao_integrations_router,
)
from testing_agent.modules.operations.routers.runtime import router as runtime_router
from testing_agent.modules.performance.routers.monitoring_connections import (
    router as monitoring_connections_router,
)
from testing_agent.modules.performance.routers.perf_tests import router as perf_tests_router
from testing_agent.modules.projects.routers.project_skills import router as project_skills_router
from testing_agent.modules.projects.routers.projects import router as projects_router
from testing_agent.modules.projects.routers.sprints import router as sprints_router
from testing_agent.modules.reporting.routers.sprint_metrics import router as sprint_metrics_router
from testing_agent.modules.reporting.routers.test_report_ai_tasks import (
    router as test_report_ai_tasks_router,
)
from testing_agent.modules.requirements.routers.requirement_software_repositories import (
    router as requirement_software_repositories_router,
)
from testing_agent.modules.requirements.routers.requirements import router as requirements_router
from testing_agent.modules.ui_testing.routers.ui_run_variables import (
    router as ui_run_variables_router,
)
from testing_agent.modules.ui_testing.routers.ui_runs import router as ui_runs_router
from testing_agent.modules.ui_testing.routers.ui_tests import router as ui_tests_router
from testing_agent.modules.workers.routers.ai_worker import router as ai_worker_router
from testing_agent.modules.workers.routers.api_worker import router as api_worker_router
from testing_agent.modules.workers.routers.integration_worker import (
    router as integration_worker_router,
)
from testing_agent.modules.workers.routers.perf_worker import router as perf_worker_router
from testing_agent.modules.workers.routers.ui_worker import router as ui_worker_router
from testing_agent.schemas.common import ApiResponse, MessageData, StatusData, UrlData
from testing_agent.services.worker_lease_monitor import lifespan


def _snake_to_camel(value: str) -> str:
    head, *tail = value.split("_")
    return head + "".join(part[:1].upper() + part[1:] for part in tail)


def _go_contract_path(path: str) -> str:
    parts = path.split("{")
    if len(parts) == 1:
        return path
    result = [parts[0]]
    for part in parts[1:]:
        name, rest = part.split("}", 1)
        result.append("{" + _snake_to_camel(name) + "}" + rest)
    return "".join(result)


def _install_go_contract_openapi(app: FastAPI) -> None:
    def custom_openapi() -> dict:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
        paths = {}
        for path, path_item in schema.get("paths", {}).items():
            contract_path = _go_contract_path(path)
            for operation in path_item.values():
                if not isinstance(operation, dict):
                    continue
                for param in operation.get("parameters", []):
                    if param.get("in") == "path" and isinstance(param.get("name"), str):
                        param["name"] = _snake_to_camel(param["name"])
            paths[contract_path] = path_item
        schema["paths"] = paths
        app.openapi_schema = schema
        return schema

    # FastAPI supports replacing this method to customize its generated schema.
    app.openapi = custom_openapi  # type: ignore[method-assign]


def create_app(settings: Settings | None = None, *, background_enabled: bool = True) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Model Testing Experience API", version="1.0.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.background_enabled = background_enabled
    app.add_middleware(ImportEnvelopeMiddleware, limits=settings.asset_import)
    app.add_middleware(RequestDiagnosticsMiddleware)
    app.add_middleware(TraceMiddleware)

    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        request.state.http_business_code = exc.code
        if request.url.path.startswith(("/v1/agent/", "/v1/agent-auth/", "/v1/agent-hub/")):
            return JSONResponse(
                status_code=exc.http_code,
                content={"code": exc.code, "message": exc.message, "data": None},
                headers={"Cache-Control": "no-store"},
            )
        if request.url.path.startswith("/internal/") and exc == ErrUnauthorized:
            return JSONResponse(status_code=401, content={"message": ErrUnauthorized.message})
        return JSONResponse(status_code=exc.http_code, content=app_error_payload(exc, exc.data))

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        if request.url.path.startswith(("/v1/agent/", "/v1/agent-auth/", "/v1/agent-hub/")):
            return await handle_app_error(request, ErrBadRequest())
        error = AppError(
            ErrBadRequest.code, validation_error_detail(list(exc.errors())), ErrBadRequest.http_code
        )
        request.state.http_business_code = error.code
        return JSONResponse(status_code=error.http_code, content=app_error_payload(error))

    @app.get("/", response_model=ApiResponse[MessageData])
    async def root():
        return success_payload({"message": "MTX server is running"})

    @app.get("/swagger/index.html", response_model=ApiResponse[UrlData])
    async def swagger_compat():
        return success_payload({"url": "/docs"})

    v1 = APIRouter(prefix="/v1")

    @v1.get("/health", response_model=ApiResponse[StatusData])
    async def health():
        return success_payload({"status": "ok"})

    v1.include_router(files_router)
    v1.include_router(test_data_router)
    v1.include_router(agent_router, tags=["Agent"])
    v1.include_router(auth_router, tags=["Auth"])
    v1.include_router(admin_users_router, tags=["Admin Users"])
    v1.include_router(runtime_router, tags=["Runtime"])
    v1.include_router(ldap_settings_router, tags=["LDAP Settings"])
    v1.include_router(projects_router, tags=["Projects"])
    v1.include_router(sprints_router, tags=["Sprints"])
    v1.include_router(requirements_router, tags=["Requirements"])
    v1.include_router(function_tests_router, tags=["Function Tests"])
    v1.include_router(case_visualization_router, tags=["Case Visualization"])
    v1.include_router(test_orders_router, tags=["Test Orders"])
    v1.include_router(bugs_router, tags=["Bugs"])
    v1.include_router(api_tests_router, tags=["API Tests"])
    v1.include_router(api_assets_router, tags=["API Assets"])
    v1.include_router(api_case_router, tags=["API Tests"])
    v1.include_router(ui_tests_router, tags=["UI Tests"])
    v1.include_router(zentao_integrations_router, tags=["Zentao Integrations"])
    v1.include_router(gitlab_integrations_router, tags=["GitLab Integrations"])
    v1.include_router(llm_integrations_router, tags=["LLM Integrations"])
    v1.include_router(monitoring_connections_router, tags=["Monitoring Connections"])
    v1.include_router(perf_tests_router, tags=["Performance Tests"])
    v1.include_router(shared_services_router, tags=["Shared Services"])
    v1.include_router(resource_bindings_router, tags=["Resource Bindings"])
    v1.include_router(requirement_software_repositories_router, tags=["Software Repositories"])
    v1.include_router(project_skills_router, tags=["Project Skills"])
    v1.include_router(sprint_metrics_router, tags=["Sprint Metrics"])
    v1.include_router(requirement_analysis_runs_router, tags=["Requirement Analysis Tasks"])
    v1.include_router(code_risk_analysis_tasks_router, tags=["Code Risk Analysis Tasks"])
    v1.include_router(repository_profile_tasks_router, tags=["Repository Profile Tasks"])
    v1.include_router(test_report_ai_tasks_router, tags=["Test Report AI Tasks"])
    v1.include_router(test_run_availability_router, tags=["Test Run Events"])
    v1.include_router(test_debug_stream_router, tags=["Test Debug Stream"])
    v1.include_router(test_run_events_router, tags=["Test Run Events"])
    v1.include_router(api_runs_router, tags=["API Runs"])
    v1.include_router(ui_runs_router, tags=["UI Runs"])
    app.include_router(v1)

    internal = APIRouter(prefix="/internal")
    internal.include_router(ui_worker_router, tags=["Internal UI Worker"])
    internal.include_router(ui_run_variables_router, tags=["Internal UI Worker"])
    internal.include_router(api_worker_router, tags=["Internal API Worker"])
    internal.include_router(ai_worker_router, tags=["Internal AI Worker"])
    internal.include_router(integration_worker_router, tags=["Internal Integration Worker"])
    internal.include_router(perf_worker_router, tags=["Internal Perf Worker"])
    app.include_router(internal)

    _install_go_contract_openapi(app)
    return app


def create_api_app() -> FastAPI:
    return create_app(background_enabled=False)


app = create_app()
