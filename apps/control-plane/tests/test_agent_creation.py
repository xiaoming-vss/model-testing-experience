import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from support.project_api import account, project
from support.project_api import api as api

from testing_agent.services.stored_file import StoredFileService


def grant(api, h, p, *ops):
    r = api.post(
        "/v1/agent-hub/pats",
        headers=h,
        json=dict(
            name="create",
            pairs=[dict(projectId=p, operation=op) for op in ops],
            expiresAt=(datetime.now(UTC) + timedelta(hours=1)).isoformat(),
        ),
    )
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["data"]["pat"]}


def setup(api):
    api.app.state.settings = replace(api.app.state.settings, agent_origin="https://studio.test")
    _, h = account(api, "author")
    return h, project(api, h)


def create(api, path, auth, data):
    body = dict(requestId=str(uuid4()), content=json.dumps(data))
    preview = api.post(path + "/preview", headers=auth, json=body)
    assert preview.status_code == 200, preview.text
    body["previewToken"] = preview.json()["data"]["previewToken"]

    def post(payload):
        return api.post(path, headers=auth, json=payload)

    assert post(dict(body, content=json.dumps(dict(data, name="changed")))).status_code == 409
    r = post(body)
    assert r.status_code == 200, r.text
    result = r.json()["data"]
    assert not result["replayed"]
    assert post(body).json()["data"] == dict(result, replayed=True)
    assert (
        api.post(
            path + "/preview",
            headers=auth,
            json=dict(requestId=str(uuid4()), content=body["content"]),
        ).status_code
        == 409
    )
    return result, body


SPRINT = dict(
    name="2026.12", startTime="2026-12-01T00:00:00+08:00", endTime="2026-12-30T00:00:00+08:00"
)


def test_isolated_permissions_and_replay(api):
    h, p = setup(api)
    sa = grant(api, h, p, "sprint:create")
    ra = grant(api, h, p, "requirement:create")
    path = f"/v1/agent/projects/{p}/sprints"
    probe = dict(requestId=str(uuid4()), content=json.dumps(SPRINT))
    assert api.post(path + "/preview", headers=ra, json=probe).status_code == 404
    assert api.post(path, headers=sa, json=probe).status_code >= 400
    assert api.post(path + "/preview", headers=sa, json=probe).status_code == 200
    assert api.get(f"/v1/projects/{p}/sprints", headers=h).json()["data"]["total"] == 0
    s, body = create(api, path, sa, SPRINT)
    other = grant(api, h, p, "sprint:create")
    assert api.post(path, headers=other, json=body).status_code == 409
    path = f"/v1/agent/sprints/{s['sprintId']}/requirements"
    assert (
        api.post(
            path + "/preview", headers=sa, json=dict(probe, content='{"name":"R"}')
        ).status_code
        == 404
    )
    r, _ = create(api, path, ra, dict(name="R"))
    assert r["sprintId"] == s["sprintId"]
    assert (
        api.get(f"/v1/sprints/{s['sprintId']}/requirements", headers=h).json()["data"]["total"] == 1
    )


class MemoryObjects:
    def __init__(self):
        self.items = {}

    def upload_ticket(self, key, size):
        return {}

    def write_html(self, key, data, filename):
        self.items[key] = data

    def read_text(self, key):
        return self.items[key].decode()

    def seal(self, src, key, size, sha, filename):
        self.items[key] = self.items[src]

    def delete(self, key):
        self.items.pop(key, None)


def storage(monkeypatch):
    items = MemoryObjects()
    monkeypatch.setattr(StoredFileService, "storage", property(lambda self: items))
    return items


def test_document(api, monkeypatch):
    items = storage(monkeypatch)
    h, p = setup(api)
    both = grant(api, h, p, "sprint:create", "requirement:create", "generation:read")
    s, _ = create(api, f"/v1/agent/projects/{p}/sprints", both, SPRINT)
    r, _ = create(
        api,
        f"/v1/agent/sprints/{s['sprintId']}/requirements",
        both,
        dict(name="R", documentContent="订单保存\n<script>"),
    )
    assert any("订单保存".encode() in v and b"<script>" not in v for v in items.items.values())
    plan = api.get(
        f"/v1/agent/requirements/{r['requirementId']}/generation/plans/detailed_cases", headers=both
    )
    assert plan.json()["data"]["nextStage"] == "extracting_text"


def test_expired_changed_target_and_request_conflicts(api, monkeypatch):
    from testing_agent.services import agent_creation

    h, p = setup(api)
    other = project(api, h, "other")
    a = grant(api, h, p, "sprint:create")
    path = f"/v1/agent/projects/{p}/sprints"
    q = dict(requestId=str(uuid4()), content=json.dumps(SPRINT))
    assert (
        api.post(f"/v1/agent/projects/{other}/sprints/preview", json=q, headers=a).status_code
        == 404
    )
    token = api.post(path + "/preview", headers=a, json=q).json()["data"]["previewToken"]
    q2 = dict(q, content=json.dumps(dict(SPRINT, name="Next")))
    token2 = api.post(path + "/preview", headers=a, json=q2).json()["data"]["previewToken"]
    with monkeypatch.context() as m:
        m.setattr(agent_creation, "now", lambda: datetime.now(UTC) + timedelta(minutes=11))
        assert (
            api.post(path, headers=a, json=dict(q, previewToken=token)).json()["message"]
            == "preview_expired"
        )
    assert api.post(path, headers=a, json=dict(q, previewToken=token)).status_code == 200
    assert (
        api.post(path, headers=a, json=dict(q2, previewToken=token2)).json()["message"]
        == "request_conflict"
    )
    audit = api.get("/v1/agent-hub/audit", headers=h).json()["data"]["items"]
    assert {e["outcome"] for e in audit if e["operation"] == "sprint.create"} >= {0, 409}
    assert "2026.12" not in json.dumps(audit)


def test_invalid_preview_never_creates(api):
    h, p = setup(api)
    auth = grant(api, h, p, "sprint:create")
    path = f"/v1/agent/projects/{p}/sprints"
    for row in [
        dict(SPRINT, name=" "),
        dict(SPRINT, startTime="2027-01-01T00:00:00Z"),
        dict(SPRINT, extra=True),
        dict(SPRINT, endTime="2027-01-01"),
        dict(SPRINT, startTime="1735689600"),
        dict(SPRINT, startTime="0001-01-01T00:00:00+08:00"),
    ]:
        body = dict(requestId=str(uuid4()), content=json.dumps(row))
        assert api.post(path + "/preview", headers=auth, json=body).status_code == 400
    assert api.get(f"/v1/projects/{p}/sprints", headers=h).json()["data"]["total"] == 0


def test_confirmation_rechecks_authorization_and_name(api):
    h, p = setup(api)
    path = f"/v1/agent/projects/{p}/sprints"
    auth = grant(api, h, p, "sprint:create")
    revoked = grant(api, h, p, "sprint:create")

    def preview(headers):
        data = dict(requestId=str(uuid4()), content=json.dumps(SPRINT))
        response = api.post(path + "/preview", headers=headers, json=data)
        return dict(data, previewToken=response.json()["data"]["previewToken"])

    first, second, stale = preview(auth), preview(auth), preview(revoked)
    assert api.post("/v1/agent/session/revoke", headers=revoked).status_code == 200
    assert api.post(path, headers=revoked, json=stale).status_code == 401
    assert api.post(path, headers=auth, json=first).status_code == 200
    conflict = api.post(path, headers=auth, json=second)
    assert conflict.status_code == 409 and conflict.json()["message"] == "name_conflict"
    assert api.get(f"/v1/projects/{p}/sprints", headers=h).json()["data"]["total"] == 1
