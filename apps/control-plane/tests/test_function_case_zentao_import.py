from __future__ import annotations

from types import SimpleNamespace

import pytest
from authorization_database import AuthorizationDatabase
from support.function_case_export import exporter as FunctionCaseExporter

from testing_agent.core.errors import AppError, ErrResourceBindingNotFound
from testing_agent.schemas.function_test_case import ImportProjectCasesToZentaoRequest
from testing_agent.services.function_test_case import FunctionTestCaseService


class FakeFunctionCaseRepository:
    session = AuthorizationDatabase()

    def __init__(self, *, include_project_binding: bool = True):
        self.suites = {
            "suite-1": SimpleNamespace(suite_id="suite-1", requirement_id="req-1"),
        }
        self.requirement = SimpleNamespace(requirement_id="req-1", sprint_id="sprint-1")
        self.sprint = SimpleNamespace(sprint_id="sprint-1", project_id="project-1")
        self.project = SimpleNamespace(project_id="project-1", user_id="user-1")
        self.cases = {
            "case-1": SimpleNamespace(
                case_id="case-1",
                suite_id="suite-1",
                title="登录成功",
                preconditions="账号已注册",
                steps="1. 输入账号\n2. 点击登录",
                expected_results="1. 进入首页\n2. 显示欢迎语",
                priority="P1",
                content_json=None,
            ),
            "case-2": SimpleNamespace(
                case_id="case-2",
                suite_id="suite-1",
                title="登录失败",
                preconditions="账号不存在",
                steps="1. 输入账号",
                expected_results="1. 提示失败",
                priority="",
                content_json=None,
            ),
        }
        self.bindings = {}
        if include_project_binding:
            self.bindings[("project", "project-1")] = SimpleNamespace(
                provider="zentao",
                instance_key="zentao-local",
                instance_url="http://zentao.local",
                connection_id="conn-1",
                remote_resource_type="project",
                remote_resource_id="11",
                remote_parent_id="",
            )

    async def get_suite(self, suite_id):
        return self.suites.get(suite_id)

    async def get_requirement(self, requirement_id):
        return self.requirement if requirement_id == self.requirement.requirement_id else None

    async def get_sprint(self, sprint_id):
        return self.sprint if sprint_id == self.sprint.sprint_id else None

    async def get_project(self, project_id):
        return self.project if project_id == self.project.project_id else None

    async def export_references(self, suite_id, case_ids=None):
        from testing_agent.domain.function_case_export import FunctionCaseExportReference

        cases = (
            (await self.list_by_suite(suite_id))
            if case_ids is None
            else [case for key, case in self.cases.items() if key in case_ids]
        )
        return [
            FunctionCaseExportReference(case.case_id, case.suite_id, case.title) for case in cases
        ]

    async def export_references_by_ids(self, case_ids):
        from testing_agent.domain.function_case_export import FunctionCaseExportReference

        return [
            FunctionCaseExportReference(case.case_id, case.suite_id, case.title)
            for key, case in self.cases.items()
            if key in case_ids
        ]

    async def suite_project_ids(self, suite_ids):
        result = {}
        for suite_id in suite_ids:
            suite = self.suites.get(suite_id)
            requirement = suite and await self.get_requirement(suite.requirement_id)
            sprint = requirement and await self.get_sprint(requirement.sprint_id)
            if sprint:
                result[suite_id] = sprint.project_id
        return result

    async def list_by_suite(self, suite_id, *, invalidated=None, ui_coverage="all"):
        return [case for case in self.cases.values() if case.suite_id == suite_id]

    async def get_case(self, case_id):
        return self.cases.get(case_id)

    async def list_cases_by_ids(self, case_ids):
        return [case for key, case in self.cases.items() if key in case_ids]

    async def get_active_binding(self, resource_type, resource_id):
        return self.bindings.get((resource_type, resource_id))


class FakeIntegrationConnectionService:
    def __init__(self):
        self.calls = []

    async def resolve_personal_connection(
        self, user_id, provider, project_id, instance_url, connection_id=""
    ):
        assert provider == "zentao"
        assert user_id == "user-1"
        return SimpleNamespace(connection_id=connection_id or "conn-1")

    async def resolve_zentao_access(self, user_id, connection_id, project_id=""):
        self.calls.append((user_id, connection_id, project_id))
        return SimpleNamespace(
            connection_id=connection_id,
            base_url="http://zentao.local",
            access_token="token-1",
        )


class FakeZentaoResourceClient:
    async def validate_target(self, *args):
        pass

    def __init__(self):
        self.calls = []

    async def create_test_cases(self, connection, body):
        self.calls.append((connection, body))
        return {
            "total": len(body["cases"]),
            "items": [
                {"id": 101 + index, "status": "success"} for index, _ in enumerate(body["cases"])
            ],
        }


@pytest.mark.asyncio
async def test_function_case_import_to_zentao_imports_all_cases():
    repository = FakeFunctionCaseRepository()
    integration_service = FakeIntegrationConnectionService()
    zentao_client = FakeZentaoResourceClient()
    service = FunctionCaseExporter(repository, integration_service, zentao_client)

    result = await service.import_to_zentao(
        "user-1",
        "suite-1",
        {"productId": 9, "executionId": 22, "storyId": 33, "moduleId": 8},
    )

    assert result["suiteId"] == "suite-1"
    assert result["productId"] == 9
    assert result["remoteProjectId"] == 11
    assert result["remoteExecutionId"] == 22
    assert result["importedCaseCount"] == 2
    assert result["items"][0] == {
        "caseId": "case-1",
        "remoteCaseId": 101,
        "status": "success",
    }
    assert integration_service.calls == [("user-1", "conn-1", "project-1")]

    _, body = zentao_client.calls[0]
    sent_cases = [request["cases"][0] for _, request in zentao_client.calls]
    assert body["productID"] == 9
    assert body["project"] == 11
    assert body["execution"] == 22
    assert body["cases"][0] == {
        "title": "登录成功",
        "module": 8,
        "story": 33,
        "pri": 1,
        "precondition": "账号已注册",
        "steps": ["1. 输入账号", "2. 点击登录"],
        "expects": ["1. 进入首页", "2. 显示欢迎语"],
    }
    assert sent_cases[1]["pri"] == 3


@pytest.mark.asyncio
async def test_function_case_import_to_zentao_imports_selected_cases():
    zentao_client = FakeZentaoResourceClient()
    service = FunctionCaseExporter(
        FakeFunctionCaseRepository(),
        FakeIntegrationConnectionService(),
        zentao_client,
    )

    result = await service.import_to_zentao(
        "user-1",
        "suite-1",
        {"productId": 9, "executionId": 22, "storyId": 33, "caseIds": ["case-2"]},
    )

    assert result["importedCaseCount"] == 1
    assert result["items"][0]["caseId"] == "case-2"
    assert zentao_client.calls[0][1]["cases"][0]["title"] == "登录失败"
    assert zentao_client.calls[0][1]["cases"][0]["module"] == 0


@pytest.mark.asyncio
async def test_function_case_import_to_zentao_rejects_missing_project_binding():
    service = FunctionCaseExporter(
        FakeFunctionCaseRepository(include_project_binding=False),
        FakeIntegrationConnectionService(),
        FakeZentaoResourceClient(),
    )

    with pytest.raises(type(ErrResourceBindingNotFound)) as exc_info:
        await service.import_to_zentao(
            "user-1", "suite-1", {"productId": 9, "executionId": 22, "storyId": 33}
        )

    assert exc_info.value.code == ErrResourceBindingNotFound.code
    assert exc_info.value.message == "请先绑定所属项目"


@pytest.mark.asyncio
async def test_function_case_list_returns_total_and_items():
    service = FunctionTestCaseService(FakeFunctionCaseRepository())

    result = await service.list("user-1", "suite-1")

    assert result["total"] == 2
    assert [item["caseId"] for item in result["items"]] == ["case-1", "case-2"]
    assert result["items"][0]["suiteId"] == "suite-1"
    assert result["items"][0]["expectedResults"] == "1. 进入首页\n2. 显示欢迎语"


@pytest.mark.asyncio
async def test_project_import_pushes_selected_cases_across_suites():
    repository = FakeFunctionCaseRepository()
    repository.suites["suite-2"] = SimpleNamespace(suite_id="suite-2", requirement_id="req-1")
    repository.cases["case-2"].suite_id = "suite-2"
    zentao_client = FakeZentaoResourceClient()
    service = FunctionCaseExporter(repository, FakeIntegrationConnectionService(), zentao_client)

    result = await service.import_project_to_zentao(
        "user-1",
        "project-1",
        {
            "productId": 9,
            "executionId": 22,
            "storyId": 33,
            "caseIds": ["case-2", "case-1"],
        },
    )

    assert result["suiteId"] == ""
    assert [item["caseId"] for item in result["items"]] == ["case-2", "case-1"]
    assert [call[1]["cases"][0]["title"] for call in zentao_client.calls] == [
        "登录失败",
        "登录成功",
    ]


@pytest.mark.asyncio
async def test_project_preview_accepts_cross_suite_selection():
    repository = FakeFunctionCaseRepository()
    repository.suites["suite-2"] = SimpleNamespace(suite_id="suite-2", requirement_id="req-1")
    repository.cases["case-2"].suite_id = "suite-2"
    service = FunctionCaseExporter(
        repository, FakeIntegrationConnectionService(), FakeZentaoResourceClient()
    )

    result = await service.preview_project(
        "user-1",
        "project-1",
        ImportProjectCasesToZentaoRequest(
            productId=9, executionId=22, storyId=33, caseIds=["case-1", "case-2"]
        ),
    )

    assert [item["caseId"] for item in result["items"]] == ["case-1", "case-2"]
    assert [item["title"] for item in result["items"]] == ["登录成功", "登录失败"]


@pytest.mark.asyncio
async def test_project_import_requires_explicit_case_selection():
    service = FunctionCaseExporter(
        FakeFunctionCaseRepository(),
        FakeIntegrationConnectionService(),
        FakeZentaoResourceClient(),
    )

    with pytest.raises(AppError) as exc_info:
        await service.import_project_to_zentao(
            "user-1",
            "project-1",
            {"productId": 9, "executionId": 22, "storyId": 33, "caseIds": []},
        )

    assert exc_info.value.code == 400


@pytest.mark.asyncio
async def test_project_import_rejects_case_from_another_project():
    class CrossProjectRepository(FakeFunctionCaseRepository):
        async def get_suite(self, suite_id):
            if suite_id == "suite-2":
                return SimpleNamespace(suite_id="suite-2", requirement_id="req-2")
            return await super().get_suite(suite_id)

        async def get_requirement(self, requirement_id):
            if requirement_id == "req-2":
                return SimpleNamespace(requirement_id="req-2", sprint_id="sprint-2")
            return await super().get_requirement(requirement_id)

        async def get_sprint(self, sprint_id):
            if sprint_id == "sprint-2":
                return SimpleNamespace(sprint_id="sprint-2", project_id="project-2")
            return await super().get_sprint(sprint_id)

        async def get_project(self, project_id):
            if project_id == "project-2":
                return SimpleNamespace(project_id="project-2", user_id="other-owner")
            return await super().get_project(project_id)

    repository = CrossProjectRepository()
    repository.suites["suite-2"] = SimpleNamespace(suite_id="suite-2", requirement_id="req-2")
    repository.cases["case-2"].suite_id = "suite-2"
    service = FunctionCaseExporter(
        repository, FakeIntegrationConnectionService(), FakeZentaoResourceClient()
    )

    with pytest.raises(AppError) as exc_info:
        await service.import_project_to_zentao(
            "user-1",
            "project-1",
            {"productId": 9, "executionId": 22, "storyId": 33, "caseIds": ["case-2"]},
        )

    assert exc_info.value.code == 3303
    assert exc_info.value.message == "所选用例已不在当前项目（1 条），请刷新列表后重新选择"


@pytest.fixture(autouse=True)
def mcp_access(monkeypatch):
    class Access:
        def __init__(self, connections):
            self.connections = connections

        async def resolve(self, user_id, project_id, expected_instance):
            return await self.connections.resolve_zentao_access(user_id, "conn-1", project_id)

    monkeypatch.setattr("testing_agent.services.function_case_export.ZentaoMcpAccess", Access)
