import json

import httpx
import pytest
from support.function_case_library import make_case, make_suite
from support.project_api import account
from support.zentao_mcp_bindings_api import api as api
from support.zentao_mcp_bindings_api import bind
from support.zentao_mcp_bindings_api import setup as setup

from testing_agent.services.mcp_client import McpClient


@pytest.fixture
def push(api, setup, monkeypatch):
    s = setup
    assert bind(api, s, 101).status_code == 200
    suite = make_suite(api, s["owner"], s["req"])
    case_ids = []
    for title in ("已有用例", "新用例", "第三用例"):
        case_ids.append(
            make_case(
                api,
                s["owner"],
                suite,
                title=title,
                priority="P1",
                content={
                    "preconditions": ["已登录"],
                    "steps": [{"action": "点击", "expected": "成功"}],
                },
            )
        )
    state = {
        "mode": "",
        "writes": [],
        "tokens": [],
        "reads": [],
        "endpoints": [],
        "case_ids": case_ids,
        "suite": suite,
    }

    state["choices"] = {case_ids[0]: 41}
    state["rows"] = {41: {"id": 41, "title": "已有用例", "product": 9, "story": 301}}

    async def handle(request):
        body = json.loads(request.content)
        if body["method"] != "tools/call":
            return await s["remote"].handle(request)
        name, args = body["params"]["name"], body["params"]["arguments"]
        state["tokens"].append(request.headers["token"])
        state["endpoints"].append(str(request.url))
        state["reads"].append(name)
        if name == "get_stories_storyID":
            data = {"story": {"id": "301", "product": "9"}}
        elif name == "get_executions_executionID_testcases":
            data = {
                "testcases": [
                    {
                        "id": identifier + 1000,
                        "case": identifier,
                        "title": row["title"],
                        "deleted": row.get("deleted"),
                    }
                    for identifier, row in state["rows"].items()
                ],
                "total": len(state["rows"]),
            }
        elif name == "get_testcases_caseID":
            data = {"testcase": state["rows"][int(args["caseID"])]}
        elif name.startswith(("post_", "put_")):
            state["writes"].append((name, args))
            if state["mode"] == "timeout" and name == "post_testcases":
                raise httpx.ReadTimeout("never expose token", request=request)
            if state["mode"] == "403":
                return httpx.Response(403)
            identifier = args.get("testcasID", max(state["rows"]) + 1)
            payload = args["payload"]
            state["rows"][identifier] = {
                "id": identifier,
                **payload,
                "product": 9,
                "steps": [
                    {"desc": action, "expect": expected}
                    for action, expected in zip(payload["steps"], payload["expects"], strict=True)
                ],
            }
            data = {"id": identifier}
        else:
            return await s["remote"].handle(request)
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": body["id"],
                "result": {"structuredContent": {"status": "success", **data}},
            },
        )

    monkeypatch.setattr(
        "testing_agent.services.zentao_mcp_cases.McpClient",
        lambda url, token: McpClient(url, token, transport=httpx.MockTransport(handle)),
    )
    monkeypatch.setattr(
        "testing_agent.services.zentao_case_gateway.McpClient",
        lambda url, token: McpClient(url, token, transport=httpx.MockTransport(handle)),
    )
    return s, state, f"/v1/function-test-suites/{suite}/zentao/testcases/import"


def test_push_updates_and_creates_without_connector(api, push):
    s, state, url = push
    response = api.post(
        url,
        headers=s["owner"],
        json={
            "productId": 9,
            "executionId": 201,
            "storyId": 301,
            "moduleId": 3,
            "choices": state["choices"],
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["importedCaseCount"] == 3 and data["status"] == "success"
    assert set(state["endpoints"]) == {"http://mcp.test/mcp"}
    assert [name for name, _ in state["writes"]] == [
        "put_testcases_testcasID",
        "post_testcases",
        "post_testcases",
    ]
    first, second, third = [args for _, args in state["writes"]]
    assert first["testcasID"] == 41 and third["payload"]["title"] == "第三用例"
    assert second["payload"] == {
        "title": "新用例",
        "module": 3,
        "story": 301,
        "pri": 1,
        "precondition": "已登录",
        "steps": ["点击"],
        "expects": ["成功"],
        "stepType": ["step"],
        "type": "feature",
        "productID": 9,
        "project": 101,
        "execution": 201,
    }
    assert set(state["tokens"]) == {"owner-token"}


def test_project_push_accepts_cases_from_multiple_suites(api, push):
    s, state, _ = push
    other_suite = make_suite(api, s["owner"], s["req"], name="suite-2")
    other_case = make_case(
        api,
        s["owner"],
        other_suite,
        title="跨集用例",
        priority="P2",
        content={
            "preconditions": ["已登录"],
            "steps": [{"action": "点击", "expected": "成功"}],
        },
    )
    url = f"/v1/projects/{s['pid']}/function-test-cases/zentao/testcases"
    case_ids = [state["case_ids"][0], other_case]
    body = {
        "productId": 9,
        "executionId": 201,
        "storyId": 301,
        "moduleId": 3,
        "choices": {**state["choices"], other_case: 0},
        "caseIds": case_ids,
    }
    preview = api.post(f"{url}/preview", headers=s["owner"], json=body)
    assert preview.status_code == 200, preview.text
    assert [item["caseId"] for item in preview.json()["data"]["items"]] == case_ids
    assert not state["writes"]

    response = api.post(f"{url}/import", headers=s["owner"], json=body)
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["suiteId"] == ""
    assert data["importedCaseCount"] == 2
    assert [item["caseId"] for item in data["items"]] == case_ids

    receipt = data["items"][1]
    reconcile = api.post(
        f"{url}/operations/{receipt['operationId']}/reconcile",
        headers=s["owner"],
        json={"resolution": "confirm", "remoteCaseId": receipt["remoteCaseId"]},
    )
    assert reconcile.status_code == 200, reconcile.text
    assert reconcile.json()["data"] == receipt
    assert [name for name, _ in state["writes"]] == [
        "put_testcases_testcasID",
        "post_testcases",
    ]


def test_project_push_requires_an_explicit_case_selection(api, push):
    s, _, _ = push
    response = api.post(
        f"/v1/projects/{s['pid']}/function-test-cases/zentao/testcases/import",
        headers=s["owner"],
        json={"productId": 9, "executionId": 201, "storyId": 301, "caseIds": []},
    )

    assert response.status_code == 400


def test_partial_write_is_reported_and_timeout_stops_remaining_cases(api, push):
    s, state, url = push
    state["mode"] = "timeout"
    response = api.post(
        url,
        headers=s["owner"],
        json={"productId": 9, "executionId": 201, "storyId": 301, "choices": state["choices"]},
    )
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert data["importedCaseCount"] == 1 and data["status"] == "partial_failure"
    assert [item["status"] for item in data["items"]] == ["success", "uncertain", "skipped"]
    assert len(state["writes"]) == 2
    assert "token" not in response.text


def test_product_and_authorization_rejection_never_write(api, push):
    s, state, url = push
    assert (
        api.post(
            url, headers=s["owner"], json={"productId": 9, "executionId": 201, "storyId": 30199}
        ).status_code
        == 400
    )
    api.delete(s["auth"], headers=s["owner"])
    assert (
        api.post(
            url,
            headers=s["owner"],
            json={"productId": 9, "executionId": 201, "storyId": 301, "choices": state["choices"]},
        ).status_code
        == 400
    )
    _, outsider = account(api, "outsider")
    assert api.post(
        url,
        headers=outsider,
        json={"productId": 9, "executionId": 201, "storyId": 301, "choices": state["choices"]},
    ).status_code in (403, 404)
    assert not state["writes"]


def test_rejected_write_is_not_counted_as_success(api, push):
    s, state, url = push
    state["mode"] = "403"
    response = api.post(
        url,
        headers=s["owner"],
        json={"productId": 9, "executionId": 201, "storyId": 301, "choices": state["choices"]},
    )
    data = response.json()["data"]
    assert data["importedCaseCount"] == 0
    assert [item["status"] for item in data["items"]] == ["failed", "skipped", "skipped"]
    assert len(state["writes"]) == 1


def test_retired_remote_read_routes_are_unavailable(api, push):
    s, _, _ = push
    for path in ["projects", "executions/201/cases", "executions/201/testtasks"]:
        assert (
            api.get(
                f"/v1/projects/{s['pid']}/integrations/zentao/connections/old/{path}",
                headers=s["owner"],
            ).status_code
            == 404
        )


def test_member_uses_own_mcp_token_and_viewer_cannot_push(api, push):
    s, state, url = push
    for name, role in [("member", "member"), ("viewer", "viewer")]:
        _, headers = account(api, name)
        assert (
            api.post(
                f"/v1/projects/{s['pid']}/members",
                headers=s["owner"],
                json={"name": name, "role": role},
            ).status_code
            == 200
        )
        if role == "member":
            assert (
                api.post(
                    url,
                    headers=headers,
                    json={
                        "productId": 9,
                        "executionId": 201,
                        "storyId": 301,
                        "choices": state["choices"],
                    },
                ).status_code
                == 400
            )
            api.put(s["auth"], headers=headers, json={"token": "member-token"})
            assert (
                api.post(
                    url,
                    headers=headers,
                    json={
                        "productId": 9,
                        "executionId": 201,
                        "storyId": 301,
                        "choices": state["choices"],
                    },
                ).status_code
                == 200
            )
            assert set(state["tokens"]) == {"member-token"}
        else:
            before = len(state["writes"])
            assert (
                api.post(
                    url,
                    headers=headers,
                    json={
                        "productId": 9,
                        "executionId": 201,
                        "storyId": 301,
                        "choices": state["choices"],
                    },
                ).status_code
                == 403
            )
            assert len(state["writes"]) == before


def test_case_push_uses_project_selected_mcp_without_an_operation_selector(api, push):
    from support.zentao_mcp_bindings_api import add_mcp

    s, state, url = push
    sid = add_mcp(api, s)
    root = api.get(f"/v1/projects/{s['pid']}/bindings", headers=s["owner"]).json()["data"]["items"][
        0
    ]
    response = api.patch(
        f"/v1/projects/{s['pid']}/bindings/{root['bindingId']}",
        headers=s["owner"],
        json={"remoteResourceId": "101", "mcpServiceId": sid},
    )
    assert response.status_code == 200, response.text
    response = api.post(
        url,
        headers=s["owner"],
        json={"productId": 9, "executionId": 201, "storyId": 301, "choices": state["choices"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["importedCaseCount"] == 3
    assert set(state["endpoints"]) == {"http://second-mcp.test/mcp"}
    assert set(state["tokens"]) == {"second-token"}


def test_same_title_requires_explicit_choice_and_preview_preserves_candidate(api, push):
    s, state, url = push
    response = api.post(
        url, headers=s["owner"], json={"productId": 9, "executionId": 201, "storyId": 301}
    )
    assert response.status_code == 200
    assert response.json()["data"]["items"][0]["status"] == "failed"
    assert not state["writes"]
    preview = api.post(
        url.removesuffix("/import") + "/preview",
        headers=s["owner"],
        json={"productId": 9, "executionId": 201, "storyId": 301},
    )
    assert preview.status_code == 200, preview.text
    first = preview.json()["data"]["items"][0]
    assert first["candidates"] == [{"id": 41, "title": "已有用例"}]
    assert first["mappedRemoteCaseId"] is None
    assert not state["writes"]


def test_deleted_binding_is_marked_in_preview_and_recreated_on_push(api, push):
    s, state, url = push
    first = api.post(
        url,
        headers=s["owner"],
        json={
            "productId": 9,
            "executionId": 201,
            "storyId": 301,
            "choices": state["choices"],
        },
    )
    assert first.status_code == 200, first.text
    assert first.json()["data"]["importedCaseCount"] == 3
    assert [name for name, _ in state["writes"]] == [
        "put_testcases_testcasID",
        "post_testcases",
        "post_testcases",
    ]
    created = [args["payload"]["title"] for name, args in state["writes"][1:]]
    assert created == ["新用例", "第三用例"]
    state["rows"][41]["deleted"] = "1"

    preview = api.post(
        url.removesuffix("/import") + "/preview",
        headers=s["owner"],
        json={"productId": 9, "executionId": 201, "storyId": 301},
    )
    assert preview.status_code == 200, preview.text
    items = {item["title"]: item for item in preview.json()["data"]["items"]}
    assert items["已有用例"]["mappedRemoteCaseId"] is None
    assert items["已有用例"]["mappedRemoteDeleted"] is True
    assert items["新用例"]["mappedRemoteCaseId"] is not None
    assert items["新用例"]["mappedRemoteDeleted"] is False

    before = len(state["writes"])
    second = api.post(
        url,
        headers=s["owner"],
        json={"productId": 9, "executionId": 201, "storyId": 301},
    )
    assert second.status_code == 200, second.text
    data = second.json()["data"]
    assert data["status"] == "success" and data["importedCaseCount"] == 3
    assert [name for name, _ in state["writes"][before:]] == [
        "post_testcases",
        "put_testcases_testcasID",
        "put_testcases_testcasID",
    ]
    assert [item["action"] for item in data["items"]] == ["create", "update", "update"]


def test_http_retry_replays_original_operations_without_writes(api, push):
    s, state, url = push
    body = {
        "productId": 9,
        "executionId": 201,
        "storyId": 301,
        "choices": state["choices"],
        "requestId": "same-request",
    }
    first = api.post(url, headers=s["owner"], json=body)
    assert first.json()["data"]["status"] == "success", first.text
    count = len(state["writes"])
    repeated = api.post(url, headers=s["owner"], json=body)
    assert repeated.json()["data"] == first.json()["data"]
    assert len(state["writes"]) == count


def test_unknown_state_survives_new_request_and_has_authorized_status_endpoint(api, push):
    s, state, url = push
    state["mode"] = "timeout"
    first = api.post(
        url,
        headers=s["owner"],
        json={"productId": 9, "executionId": 201, "storyId": 301, "choices": state["choices"]},
    ).json()["data"]
    uncertain = first["items"][1]
    writes = len(state["writes"])
    repeated = api.post(
        url,
        headers=s["owner"],
        json={
            "productId": 9,
            "executionId": 201,
            "storyId": 301,
            "caseIds": [uncertain["caseId"]],
            "requestId": "different-request",
        },
    )
    assert repeated.json()["data"]["importedCaseCount"] == 0
    assert len(state["writes"]) == writes
    assert repeated.json()["data"]["items"][0]["status"] == "uncertain"


def test_retry_does_not_include_cases_added_after_original_batch(api, push):
    s, state, url = push
    body = {
        "productId": 9,
        "executionId": 201,
        "storyId": 301,
        "choices": state["choices"],
        "requestId": "frozen-batch",
    }
    first = api.post(url, headers=s["owner"], json=body)
    assert first.json()["data"]["importedCaseCount"] == 3, first.text
    suite = url.split("/")[3]
    # Even a newly added unfinished draft must not change the original batch or its receipt.
    make_case(api, s["owner"], suite, title="提交之后新增的未完成草稿")
    repeated = api.post(url, headers=s["owner"], json=body)
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["data"] == first.json()["data"]
    assert len(state["writes"]) == 3


def test_request_identity_cannot_be_reused_for_a_disjoint_case_selection(api, push):
    s, state, url = push
    suite = url.split("/")[3]
    cases = api.get(f"/v1/function-test-suites/{suite}/cases", headers=s["owner"]).json()["data"][
        "items"
    ]
    first = api.post(
        url,
        headers=s["owner"],
        json={
            "productId": 9,
            "executionId": 201,
            "storyId": 301,
            "choices": state["choices"],
            "caseIds": [cases[0]["caseId"]],
            "requestId": "one-batch",
        },
    )
    assert first.json()["data"]["status"] == "success", first.text
    second = api.post(
        url,
        headers=s["owner"],
        json={
            "productId": 9,
            "executionId": 201,
            "storyId": 301,
            "caseIds": [cases[1]["caseId"]],
            "requestId": "one-batch",
        },
    )
    assert second.status_code == 409, second.text
    assert len(state["writes"]) == 1
