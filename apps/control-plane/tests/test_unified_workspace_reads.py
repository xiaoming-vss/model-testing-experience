"""Safe optional workspace read contracts."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from testing_agent.repositories.config_profile_context import read_config_profile_context
from testing_agent.schemas.generation_chain import ChainStageView


def test_count_omission():
    stage = ChainStageView(stage="generate", label="", order=0, state="not_started")
    assert "interfaceCount" not in stage.model_dump(by_alias=True)
    assert (
        stage.model_copy(update={"interface_count": 2}).model_dump(by_alias=True)["interfaceCount"]
        == 2
    )


@pytest.mark.parametrize("mode", ["missing", "invalidated", "malformed", "valid"])
def test_profile_context(mode):
    items = [
        dict(
            repositoryId=str(i),
            pathWithNamespace=f"group/{i}",
            role=role,
            responsibilitySummary="service",
            techStack=[],
            keyPaths=[],
            confidence=1,
            evidence=[],
        )
        for i, role in enumerate(["frontend", "backend", "fullstack"])
    ]
    candidate = SimpleNamespace(
        candidate_id="candidate",
        content=json.dumps({"repositories": items, "overallSummary": "summary"}),
    )
    if mode == "malformed":
        candidate.content = "bad"
    slot = SimpleNamespace(
        source_candidate_id="candidate", invalidated_at=1 if mode == "invalidated" else None
    )
    session = AsyncMock()
    session.execute.return_value = SimpleNamespace(
        one_or_none=lambda: None if mode == "missing" else (slot, candidate)
    )
    session.scalars.return_value = SimpleNamespace(
        all=lambda: [
            SimpleNamespace(
                software_repository_id=f"platform-{i}",
                name=f"repo-{i}",
                repository_project_id=str(i),
                repository_path=f"group/{i}",
                clone_url="https://secret:password@example.test",
            )
            for i in range(3)
        ]
    )
    result = asyncio.run(read_config_profile_context(session, "requirement", "project"))
    data = result.model_dump(by_alias=True)
    assert result.has_adopted_profile == (mode == "valid")
    assert result.invalidated == (mode == "invalidated")
    assert [r.role for r in result.backend_repositories] == (
        ["backend", "fullstack"] if mode == "valid" else []
    )
    assert "secret" not in json.dumps(data)
    assert "connectionId" not in json.dumps(data)
    if mode == "valid":
        assert set(data["backendRepositories"][0]) == {"softwareRepositoryId", "name", "role"}


@pytest.mark.parametrize(
    "stage,adopted,content,expected",
    [
        ("interface_config", True, '{"interfaceIds":["a","a","b"]}', 2),
        ("interface_config", False, '{"interfaceIds":["a"]}', None),
        ("interface_config", True, "broken", None),
        ("interface_extract", True, '{"interfaceIds":["a"]}', None),
    ],
)
def test_overview_count(monkeypatch, stage, adopted, content, expected):
    from testing_agent.services.stage_storage import chain_view

    row = SimpleNamespace(
        stage=stage,
        current_candidate_id="candidate" if adopted else None,
        interface_content=content,
        active_attempt_id=None,
        last_attempt_at=None,
        observed_capture_failure_id=None,
        last_attempt_id=None,
        last_status=None,
        last_error=None,
        confirmed_at=None,
        invalidated_at=None,
        candidate_count=1,
        module_attempt=None,
    )
    monkeypatch.setattr(chain_view, "read_candidate_chain_status", AsyncMock(return_value=[row]))
    monkeypatch.setattr(chain_view, "interface_configuration_state", AsyncMock(return_value=None))
    result = asyncio.run(
        chain_view.build_chain_view(
            AsyncMock(), "req", "api", SimpleNamespace(task_id="task"), detail=False
        )
    )
    for item in result.stages:
        data = item.model_dump(by_alias=True)
        if item.stage == stage and expected is not None:
            assert data["interfaceCount"] == expected
        else:
            assert "interfaceCount" not in data
