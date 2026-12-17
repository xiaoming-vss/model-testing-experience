import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from support.project_api import account, project, requirement
from support.project_api import api as api

from testing_agent.models.agent import AgentAudit
from testing_agent.repositories.agent import AgentRepository


def expiry(hours=1):
    return (datetime.now(UTC) + timedelta(hours=hours)).isoformat()


def setup(api):
    api.app.state.settings = replace(api.app.state.settings, agent_origin="https://studio.test")
    _, headers = account(api, "alice")
    return headers, project(api, headers)


def issue(api, headers, pid):
    pairs = [
        {"projectId": pid, "operation": action + ":read"}
        for action in ("case", "requirement", "sprint", "project")
    ]
    response = api.post(
        "/v1/agent-hub/pats",
        headers=headers,
        json={"name": "ci", "pairs": pairs, "expiresAt": expiry()},
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    data = response.json()["data"]
    return {"Authorization": "Bearer " + data["pat"]}, data["grantId"]


def test_pat_flow(api):
    h, p = setup(api)
    r = requirement(api, h, p)
    other = project(api, h, "hidden")
    secret = requirement(api, h, other)
    suite = api.post(
        f"/v1/requirements/{r}/function-test-suites", headers=h, json={"name": "suite"}
    ).json()["data"]["suiteId"]
    case = api.post(
        f"/v1/function-test-suites/{suite}/cases", headers=h, json={"title": "refund"}
    ).json()["data"]["caseId"]
    token, gid = issue(api, h, p)

    def read(path):
        res = api.get("/v1/agent/" + path, headers=token)
        assert res.status_code == 200, res.text
        return res.json()["data"]

    assert set(read("user")) == {"userId", "name"}
    assert read("projects") == {"items": [{"projectId": p, "name": "shared"}], "total": 1}
    sid = read(f"projects/{p}/sprints")["items"][0]["sprintId"]
    assert read(f"sprints/{sid}/requirements")["total"] == 1
    assert "documentDownloadUrl" not in read(f"requirements/{r}")
    assert (
        read(f"projects/{p}/function-test-cases?requirementId={r}&invalidated=false")["total"] == 1
    )
    assert read(f"function-test-cases/{case}")["title"] == "refund"
    for path in (
        f"requirements/{secret}",
        f"projects/{other}/sprints",
        f"projects/{p}/function-test-cases?requirementId={secret}",
    ):
        assert api.get("/v1/agent/" + path, headers=token).status_code == 404
    assert api.get("/v1/user", headers=token).status_code == 401
    assert api.get("/v1/agent/user", headers=h).status_code == 401
    assert api.get("/v1/agent/projects?authorization=bad", headers=token).status_code == 400
    for path in ("audit", "grants"):
        res = api.get("/v1/agent-hub/" + path, headers=h)
        assert res.json()["data"]["items"] and "mtx_pat_" not in res.text
    for _ in range(2):
        assert api.post(f"/v1/agent-hub/grants/{gid}/revoke", headers=h).status_code == 200
    assert api.get("/v1/agent/user", headers=token).status_code == 401


def test_device(api):
    h, p = setup(api)
    d = api.post(
        "/v1/agent-auth/device", json={"clientName": "test", "operations": ["case:read"]}
    ).json()["data"]
    assert d["expiresIn"] == 600
    a = api.post(
        "/v1/agent-hub/device/inspect", headers=h, json={"userCode": d["userCode"]}
    ).json()["data"]
    body = {
        "requestId": a["requestId"],
        "decision": "approve",
        "pairs": [{"projectId": p, "operation": "project:read"}],
        "expiresAt": expiry(),
    }

    def decide():
        return api.post("/v1/agent-hub/device/decision", headers=h, json=body)

    assert decide().status_code == 400
    body["pairs"][0]["operation"] = "case:read"
    assert decide().status_code == 200
    assert decide().status_code == 404

    def exchange():
        return api.post("/v1/agent-auth/exchange", json={"deviceCode": d["deviceCode"]})

    response = exchange()
    assert response.status_code == 200, response.text
    assert exchange().status_code == 401
    tok = {"Authorization": "Bearer " + response.json()["data"]["accessToken"]}
    assert api.get("/v1/agent/projects", headers=tok).json()["data"]["items"] == []
    assert api.post("/v1/agent/session/revoke", headers=tok).status_code == 200


def test_bounds_and_retention(api):
    h, p = setup(api)
    pair = {"projectId": p, "operation": "case:read"}
    for pairs, hours in (([], 1), ([pair, pair], 1), ([pair], 721), ([pair], -1)):
        assert (
            api.post(
                "/v1/agent-hub/pats",
                headers=h,
                json={"name": "ci", "pairs": pairs, "expiresAt": expiry(hours)},
            ).status_code
            == 400
        )
    issue(api, h, p)

    async def check():
        async with api.app.state.test_sessions() as session:
            assert await session.scalar(select(AgentAudit))
            await AgentRepository(session).cleanup(datetime.now(UTC) + timedelta(days=91))
            assert await session.scalar(select(AgentAudit)) is None

    asyncio.run(check())


def test_live_downgrade_disable_and_isolation(api):
    owner, p = setup(api)
    r = requirement(api, owner, p)
    user, member = account(api, "tester")
    uid = user["userId"]
    assert (
        api.post(
            f"/v1/projects/{p}/members", headers=owner, json={"name": "tester", "role": "viewer"}
        ).status_code
        == 200
    )
    token, gid = issue(api, member, p)
    path = f"/v1/agent/requirements/{r}"
    assert api.get(path, headers=token).status_code == 200
    assert api.post(f"/v1/agent-hub/grants/{gid}/revoke", headers=owner).status_code == 404
    assert (
        api.patch(
            f"/v1/projects/{p}/members/{uid}", headers=owner, json={"role": "developer"}
        ).status_code
        == 200
    )
    assert api.get(path, headers=token).status_code == 404
    assert api.delete(f"/v1/projects/{p}/members/{uid}", headers=owner).status_code == 200
    assert api.get("/v1/agent/projects", headers=token).json()["data"]["total"] == 0
    api.app.state.settings = replace(api.app.state.settings, agent_origin="")
    assert api.get("/v1/agent/user", headers=token).status_code == 404
    assert api.post(f"/v1/agent-hub/grants/{gid}/revoke", headers=member).status_code == 200


def test_device_throttle_and_deny(api):
    h, _ = setup(api)
    d = api.post(
        "/v1/agent-auth/device", json={"clientName": "test", "operations": ["case:read"]}
    ).json()["data"]
    code = {"deviceCode": d["deviceCode"]}
    for state in ("pending", "slow_down"):
        assert api.post("/v1/agent-auth/exchange", json=code).json()["data"]["state"] == state

    def inspect():
        return api.post("/v1/agent-hub/device/inspect", headers=h, json={"userCode": d["userCode"]})

    rid = inspect().json()["data"]["requestId"]
    assert (
        api.post(
            "/v1/agent-hub/device/decision", headers=h, json={"requestId": rid, "decision": "deny"}
        ).status_code
        == 200
    )
    assert api.post("/v1/agent-auth/exchange", json=code).status_code == 403
    for _ in range(9):
        assert inspect().status_code == 404
    assert inspect().status_code == 429


def test_account_version_and_expiry(api, monkeypatch):
    from testing_agent.services import agent_access

    h, p = setup(api)
    t, _ = issue(api, h, p)
    point = agent_access.now()
    with monkeypatch.context() as clock:
        clock.setattr(agent_access, "now", lambda: point + timedelta(hours=2))
        assert api.get("/v1/agent/user", headers=t).status_code == 401
    assert (
        api.put(
            "/v1/user/password",
            headers=h,
            json={"oldPassword": "test-password", "newPassword": "new-test-password"},
        ).status_code
        == 200
    )
    assert api.get("/v1/agent/user", headers=t).status_code == 401


def test_concurrent_exchange(api):
    from concurrent.futures import ThreadPoolExecutor

    h, p = setup(api)
    device = api.post(
        "/v1/agent-auth/device", json={"clientName": "test", "operations": ["case:read"]}
    ).json()["data"]
    rid = api.post(
        "/v1/agent-hub/device/inspect", headers=h, json={"userCode": device["userCode"]}
    ).json()["data"]["requestId"]
    assert (
        api.post(
            "/v1/agent-hub/device/decision",
            headers=h,
            json={
                "requestId": rid,
                "decision": "approve",
                "pairs": [{"projectId": p, "operation": "case:read"}],
                "expiresAt": expiry(),
            },
        ).status_code
        == 200
    )

    def redeem(_):
        return api.post(
            "/v1/agent-auth/exchange", json={"deviceCode": device["deviceCode"]}
        ).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(redeem, range(2))) == [200, 401]
    assert len(api.get("/v1/agent-hub/grants", headers=h).json()["data"]["items"]) == 1


def test_agent_graph_does_not_initialize_workspace(api):
    from testing_agent.models.ai_generate_task import AiGenerateTask
    from testing_agent.models.generation_candidates import RequirementGenerationChain
    from testing_agent.models.worker_task import WorkerTask

    h, p = setup(api)
    r = requirement(api, h, p)
    from testing_agent.models.ai_generation_attempt import AiGenerationAttempt
    from testing_agent.models.generation_candidates import (
        AiGenerationCandidate,
        AiGenerationStageContent,
    )

    async def inventory():
        async with api.app.state.test_sessions() as session:
            models = (
                RequirementGenerationChain,
                AiGenerateTask,
                WorkerTask,
                AiGenerationAttempt,
                AiGenerationCandidate,
                AiGenerationStageContent,
            )
            return [
                set(await session.scalars(select(model.__table__.primary_key.columns[0])))
                for model in models
            ]

    before = asyncio.run(inventory())
    path = f"/v1/agent/requirements/{r}/generation"
    permissions = api.get("/v1/agent-hub/grants", headers=h).json()["data"]["supportedOperations"]
    assert {"generation:read", "candidate:read"} <= set(permissions)
    assert (
        api.post(
            "/v1/agent-auth/device", json={"clientName": "new-cli", "operations": permissions}
        ).status_code
        == 200
    )
    legacy, _ = issue(api, h, p)
    assert api.get(path, headers=legacy).status_code == 404
    body = {
        "name": "graph",
        "pairs": [{"projectId": p, "operation": "generation:read"}],
        "expiresAt": expiry(),
    }
    pat = api.post("/v1/agent-hub/pats", headers=h, json=body).json()["data"]["pat"]
    token = {"Authorization": "Bearer " + pat}
    stages = api.get(path, headers=token).json()["data"]["stages"]
    assert {s["kind"] for s in stages} == {"requirement_analysis", "function", "api", "perf", "ui"}
    assert all(s["state"] == "not_started" for s in stages)
    status = path + "/function/stages/detailed_cases"
    assert api.get(status, headers=token).json()["data"]["optionalStages"] == [
        "historical_test_case_verification"
    ]
    assert api.get(status + "/candidates", headers=token).json()["data"] == {
        "total": 0,
        "items": [],
    }
    assert api.get(path + "/function/stages/missing", headers=token).status_code == 400

    plan = path + "/plans/case_names"
    assert api.get(plan, headers=legacy).status_code == 404
    assert api.get(plan + "?regenerate=true&regenerate=false", headers=token).status_code == 400
    assert api.get(path + "/plans/import", headers=token).status_code == 400
    data = api.get(plan, headers=token).json()["data"]
    assert (
        data["nextStage"] == "extracting_text" and data["steps"][0]["action"] == "missing_document"
    )
    assert asyncio.run(inventory()) == before
