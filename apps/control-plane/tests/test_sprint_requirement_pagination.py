"""Sprint requirement list pagination and metadata-only payloads."""

import asyncio
from datetime import date

from support.database_read_paths import NOW
from support.project_api import account, project
from support.project_api import api as api  # noqa: F401

from testing_agent.models.requirement import Requirement
from testing_agent.models.sprint_daily_metrics import SprintDailyMetrics


def _seed_requirements(api, sprint_id: str) -> None:
    async def seed():
        async with api.app.state.test_sessions() as session:
            session.add_all(
                [
                    Requirement(
                        requirement_id=f"requirement-{index}",
                        sprint_id=sprint_id,
                        name=f"requirement-{index}",
                        document_type="richtext",
                        document_content="large-body",
                        document_filename=f"requirement-{index}.html",
                        created_at=NOW,
                    )
                    for index in range(25)
                ]
            )
            await session.commit()

    asyncio.run(seed())


def _sprint(api, owner, project_id: str) -> str:
    response = api.post(
        f"/v1/projects/{project_id}/sprints",
        headers=owner,
        json={
            "name": "iteration",
            "startTime": "2026-09-01T00:00:00Z",
            "endTime": "2026-10-01T00:00:00Z",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]["sprintId"]


def test_sprint_requirements_paginate_without_document_content(api):  # noqa: F811
    _, owner = account(api, "owner")
    project_id = project(api, owner)
    sprint_id = _sprint(api, owner, project_id)
    _seed_requirements(api, sprint_id)

    first = api.get(f"/v1/sprints/{sprint_id}/requirements?page=1&pageSize=20", headers=owner)
    assert first.status_code == 200, first.text
    data = first.json()["data"]
    assert data["total"] == 25
    assert [item["requirementId"] for item in data["items"]] == [
        f"requirement-{index}" for index in range(24, 4, -1)
    ]
    assert all("documentContent" not in item for item in data["items"])
    assert data["items"][0]["documentFilename"] == "requirement-24.html"

    second = api.get(
        f"/v1/sprints/{sprint_id}/requirements?page=2&pageSize=20", headers=owner
    ).json()["data"]
    assert second["total"] == 25
    assert [item["requirementId"] for item in second["items"]] == [
        f"requirement-{index}" for index in range(4, -1, -1)
    ]

    beyond = api.get(
        f"/v1/sprints/{sprint_id}/requirements?page=3&pageSize=20", headers=owner
    ).json()["data"]
    assert beyond == {"total": 25, "items": []}

    default_page = api.get(f"/v1/sprints/{sprint_id}/requirements", headers=owner).json()["data"]
    assert default_page["total"] == 25
    assert len(default_page["items"]) == 20


def test_sprint_requirements_bounds_access_and_detail_content(api):  # noqa: F811
    _, owner = account(api, "owner")
    project_id = project(api, owner)
    sprint_id = _sprint(api, owner, project_id)
    _seed_requirements(api, sprint_id)

    for params in ["page=0", "pageSize=0", "pageSize=101"]:
        assert (
            api.get(f"/v1/sprints/{sprint_id}/requirements?{params}", headers=owner).status_code
            == 400
        )

    _, outsider = account(api, "outsider")
    assert api.get(f"/v1/sprints/{sprint_id}/requirements", headers=outsider).status_code == 403

    detail = api.get("/v1/requirements/requirement-0", headers=owner)
    assert detail.status_code == 200, detail.text
    assert detail.json()["data"]["documentContent"] == "large-body"


def test_sprint_list_includes_requirement_count_and_latest_pass_rate(api):  # noqa: F811
    _, owner = account(api, "owner")
    project_id = project(api, owner)
    sprint_a = _sprint(api, owner, project_id)
    sprint_b = api.post(
        f"/v1/projects/{project_id}/sprints",
        headers=owner,
        json={
            "name": "empty-iteration",
            "startTime": "2026-10-02T00:00:00Z",
            "endTime": "2026-10-20T00:00:00Z",
        },
    ).json()["data"]["sprintId"]
    _seed_requirements(api, sprint_a)

    async def seed_metrics():
        async with api.app.state.test_sessions() as session:
            session.add_all(
                [
                    SprintDailyMetrics(
                        project_id=project_id,
                        sprint_id=sprint_a,
                        snapshot_date=date(2026, 9, 10),
                        function_case_total=10,
                        function_case_executed=10,
                        function_case_pending=0,
                        function_case_success=5,
                        function_case_failed=5,
                    ),
                    SprintDailyMetrics(
                        project_id=project_id,
                        sprint_id=sprint_a,
                        snapshot_date=date(2026, 9, 12),
                        function_case_total=20,
                        function_case_executed=16,
                        function_case_pending=4,
                        function_case_success=15,
                        function_case_failed=1,
                        api_case_total=5,
                        api_case_executed=4,
                        api_case_pending=1,
                        api_case_success=4,
                        api_case_failed=0,
                    ),
                    SprintDailyMetrics(
                        project_id=project_id,
                        sprint_id=sprint_b,
                        snapshot_date=date(2026, 10, 5),
                        function_case_total=10,
                        function_case_executed=0,
                        function_case_pending=10,
                        function_case_success=0,
                        function_case_failed=0,
                    ),
                ]
            )
            await session.commit()

    asyncio.run(seed_metrics())

    listed = api.get(f"/v1/projects/{project_id}/sprints", headers=owner)
    assert listed.status_code == 200, listed.text
    by_id = {item["sprintId"]: item for item in listed.json()["data"]["items"]}
    assert by_id[sprint_a]["requirementCount"] == 25
    assert by_id[sprint_a]["passRate"] == 95.0
    assert by_id[sprint_b]["requirementCount"] == 0
    assert by_id[sprint_b]["passRate"] is None
