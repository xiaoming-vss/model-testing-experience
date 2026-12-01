"""资源绑定服务 provider 分发。

覆盖请求 schema 的 provider 必填与禅道路径；GitLab 项目群组绑定已移除，
迭代/需求级绑定不再提供。
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError
from support.resource_binding_providers import (
    FakeMcpAccess as FakeMcpAccess,
)
from support.resource_binding_providers import (
    FakeRepository as FakeRepository,
)
from support.resource_binding_providers import (
    RecordingConnectionService as RecordingConnectionService,
)
from support.resource_binding_providers import (
    RecordingZentaoClient as RecordingZentaoClient,
)
from support.resource_binding_providers import (
    _request as _request,
)

from testing_agent.core.errors import ErrBadRequest, ErrNotFound
from testing_agent.schemas.resource_binding import ResourceBindingRequest
from testing_agent.services.resource_binding import ResourceBindingService


def test_request_schema_requires_explicit_provider():
    body = {k: v for k, v in _request().items() if k != "provider"}
    with pytest.raises(ValidationError):
        ResourceBindingRequest(**body)


def test_request_schema_rejects_unknown_provider():
    with pytest.raises(ValidationError):
        ResourceBindingRequest(**_request(provider="github"))


def test_request_schema_accepts_gitlab_provider():
    request = ResourceBindingRequest(**_request(provider="gitlab"))
    assert request.provider == "gitlab"


@pytest.mark.asyncio
@pytest.mark.parametrize("resource_type", ["sprint", "requirement"])
async def test_iteration_and_requirement_bindings_are_not_supported(resource_type):
    repository = FakeRepository()
    service = ResourceBindingService(
        repository,
        RecordingConnectionService(),
        RecordingZentaoClient(),
        zentao_access=FakeMcpAccess(),
    )

    with pytest.raises(type(ErrNotFound)):
        await service.create(
            resource_type,
            "local-1",
            _request(provider="zentao", remoteResourceId="201"),
            "user-1",
        )

    assert repository.rows == []


@pytest.mark.asyncio
async def test_service_rejects_unknown_provider():
    repository = FakeRepository()
    service = ResourceBindingService(
        repository,
        RecordingConnectionService(),
        RecordingZentaoClient(),
        zentao_access=FakeMcpAccess(),
    )

    with pytest.raises(type(ErrBadRequest)) as exc_info:
        await service.create("project", "project-1", _request(provider="github"), "user-1")

    assert exc_info.value.code == ErrBadRequest.code
