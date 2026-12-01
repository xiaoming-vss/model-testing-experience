"""List HTTP contracts: bounded payloads, batch code bindings and project isolation."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import event
from support.project_api import account, api, project  # noqa: F401

from testing_agent.models.requirement import Requirement
from testing_agent.models.requirement_software_repository import (
    RequirementSoftwareRepository,
)
from testing_agent.models.software_repository import SoftwareRepository
from testing_agent.models.sprint import Sprint

NOW = datetime(2026, 10, 4, tzinfo=UTC)


@pytest.fixture
def lists(api):  # noqa: F811
    user, owner = account(api, "owner")
    _, outsider = account(api, "outsider")
    pid = project(api, owner)
    other = project(api, owner, "other")

    async def seed():
        async with api.app.state.test_sessions() as session:
            session.add_all(
                [
                    Sprint(
                        sprint_id=sid,
                        project_id=p,
                        name=sid,
                        start_time=NOW,
                        end_time=NOW + timedelta(days=1),
                        created_at=NOW,
                    )
                    for sid, p in [("s1", pid), ("s2", pid), ("foreign", other)]
                ]
            )
            await session.flush()
            session.add_all(
                [
                    Requirement(
                        requirement_id=f"r{i}",
                        sprint_id="s1",
                        name=f"需求{i}",
                        document_content="large body " * 10_000,
                        created_at=NOW,
                    )
                    for i in range(25)
                ]
            )
            session.add(
                Requirement(requirement_id="foreign-r", sprint_id="foreign", name="其他项目")
            )
            await session.flush()
            for name in ("gitlab", "gitlab2"):
                session.add(
                    SoftwareRepository(
                        software_repository_id=f"repository-{name}",
                        project_id=pid,
                        name=f"软件仓库-{name}",
                        base_path="",
                        repository_project_id=name,
                        repository_path=f"team/{name}",
                        repository_instance_url="https://gitlab.example.com",
                        created_by_user_id=user["userId"],
                    )
                )
            await session.flush()
            session.add_all(
                [
                    RequirementSoftwareRepository(
                        requirement_id="r22",
                        software_repository_id=f"repository-{name}",
                        branch="dev",
                        baseline_branch="main",
                        created_by_user_id=user["userId"],
                    )
                    for name in ("gitlab", "gitlab2")
                ]
            )
            await session.commit()

    asyncio.run(seed())
    sql = []
    engine = api.app.state.test_sessions.kw["bind"].sync_engine

    def record(_conn, _cursor, statement, _parameters, _context, _many):
        sql.append(statement)

    event.listen(engine, "before_cursor_execute", record)

    def read(path, *, as_outsider=False):
        return api.get(path, headers=outsider if as_outsider else owner)

    yield read, pid, sql
    event.remove(engine, "before_cursor_execute", record)


def test_requirement_pages_batch_code_bindings_and_do_not_load_document_bodies(lists):
    read, pid, sql = lists
    first = read(f"/v1/projects/{pid}/requirements?page=1&pageSize=20&sprintId=s1")
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["total"] == 25
    assert len(data["items"]) == 20
    assert [row["requirementId"] for row in data["items"]] == [f"r{i}" for i in range(24, 4, -1)]
    assert data["items"][0]["sprintName"] == "s1"
    assert all("zentaoBinding" not in row for row in data["items"])
    assert data["items"][2]["codeBindings"] == [
        {"repository": "team/gitlab", "branch": "dev", "baselineBranch": "main"},
        {"repository": "team/gitlab2", "branch": "dev", "baselineBranch": "main"},
    ]
    assert all(row["codeBindings"] == [] for row in data["items"] if row["requirementId"] != "r22")
    assert "must-not-leak" not in first.text
    assert data["items"][0]["createdAt"]
    assert all("documentContent" not in row for row in data["items"])
    assert len([s for s in sql if "FROM requirement_software_repositories" in s]) == 1
    assert not any("requirements.document_content" in s for s in sql)
    second = read(f"/v1/projects/{pid}/requirements?page=2&pageSize=20").json()["data"]
    assert second["total"] == 25
    assert [row["requirementId"] for row in second["items"]] == [f"r{i}" for i in range(4, -1, -1)]
    assert read(f"/v1/projects/{pid}/requirements?sprintId=s2").json()["data"] == {
        "total": 0,
        "items": [],
    }
    # Existing detail consumers retain their document-content contract.
    detail = read("/v1/requirements/r24").json()["data"]
    assert detail["documentContent"].startswith("large body")


def test_sprint_list_omits_removed_zentao_bindings(lists):
    read, pid, sql = lists
    response = read(f"/v1/projects/{pid}/sprints")
    assert response.status_code == 200, response.text
    rows = {row["sprintId"]: row for row in response.json()["data"]["items"]}
    assert set(rows) == {"s1", "s2"}
    assert all("zentaoBinding" not in row for row in rows.values())
    assert not any("FROM resource_bindings" in s for s in sql)


def test_project_requirement_lists_validate_scope_and_page_bounds(lists):
    read, pid, _ = lists
    assert read(f"/v1/projects/{pid}/requirements", as_outsider=True).status_code == 403
    assert read(f"/v1/projects/{pid}/requirements?sprintId=foreign").status_code == 404
    for params in ["page=0", "pageSize=0", "pageSize=101", "sprintId="]:
        assert read(f"/v1/projects/{pid}/requirements?{params}").status_code == 400
    beyond = read(f"/v1/projects/{pid}/requirements?page=3&pageSize=20").json()["data"]
    assert beyond == {"total": 25, "items": []}
