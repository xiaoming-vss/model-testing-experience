"""ADR 0094 project library, static coverage and ordered reference containers."""

import pytest
from support.function_case_library import list_library, make_case, make_suite
from support.mysql_initialization import mysql as mysql
from support.project_api import account, project, project_api_session, requirement


@pytest.fixture(params=["sqlite", "mysql"])
def api(tmp_path, monkeypatch, request):
    database = request.getfixturevalue("mysql") if request.param == "mysql" else None
    yield from project_api_session(tmp_path, monkeypatch, database=database)


@pytest.fixture
def library(api):
    _, owner = account(api, "owner")
    pid = project(api, owner)
    rid = requirement(api, owner, pid)

    def call(method, path, body=None, status=200):
        response = api.request(method, "/v1/" + path, headers=owner, json=body)
        assert response.status_code == status, response.text
        return response.json().get("data")

    return owner, pid, rid, call


def test_library_crud_import_filters_and_debug(library):
    _, pid, rid, call = library
    base = f"projects/{pid}/ui-test-cases"
    case = call("POST", base, dict(name="登录", stepsJson=[], module="权限", requirementId=rid))
    path = f"ui-test-cases/{case['caseId']}"
    assert case["requirementName"] and case["suiteRefs"] == []
    call("POST", base, dict(name="登录", stepsJson=[]), 400)
    step = {"orderNo": 1, "stepName": "刷新", "keyword": "reload"}
    assert (
        call("POST", base + "/import", dict(name="退出", stepsJson=[step]))["importedStepCount"]
        == 1
    )
    assert call("GET", base + "/summary") == dict(
        total=2,
        unboundCount=2,
        needsReviewCount=0,
        invalidatedCount=0,
        modules=[dict(name="", count=1), dict(name="权限", count=1)],
    )
    page = call(
        "GET",
        base + f"?requirementId={rid}&module=权限&keyword=登&bindingStatus=unbound&pageSize=1",
    )
    assert page["total"] == page["pageSize"] == 1 and "stepsJson" not in page["items"][0]
    assert call("PATCH", path, dict(name="登录新版", stepsJson=[step]))["requirementId"] == rid
    assert call("PATCH", path, dict(requirementId=None))["requirementId"] is None
    env = call(
        "POST",
        f"projects/{pid}/api-environments",
        dict(kind="ui", name="env", baseUrl="https://example.test"),
    )
    run = call(
        "POST", path + "/debug-run", dict(environmentId=env["environmentId"], headless=False)
    )
    assert run["suiteId"] is None and run["snapshot"]["suite"]["headless"] is False
    assert run["snapshot"]["suite"]["screenshotPolicy"] == "on_failure"
    call("DELETE", path)
    call("GET", path, status=404)
    assert call("GET", base)["total"] == 1


def test_static_coverage_and_review(api, library):
    owner, pid, rid, call = library
    suite = make_suite(api, owner, rid)
    fc = make_case(api, owner, suite, title="登录", module="权限")
    second = make_case(api, owner, suite, title="退出")
    base = f"projects/{pid}/ui-test-cases"
    ui, other = [call("POST", base, dict(name=name, stepsJson=[]))["caseId"] for name in ("A", "B")]
    links = f"ui-test-cases/{ui}/function-links"
    data = dict(functionCaseId=fc, coverage="partial", limitations="仅成功")
    link = call("POST", links, data)
    assert link["functionCaseModule"] == "权限" and not link["needsReview"]
    call("POST", links, data, 400)
    assert list_library(api, owner, pid, uiCoverage="partial")["total"] == 1
    assert list_library(api, owner, pid, uiCoverage="none")["items"][0]["caseId"] == second
    url = links + "/" + link["linkId"]
    assert call("PATCH", url, dict(coverage="full", limitations=""))["coverage"] == "full"
    call("POST", links, dict(functionCaseId=second, coverage="partial"))
    call("POST", f"ui-test-cases/{other}/function-links", data)
    coverage = list_library(api, owner, pid, uiCoverage="full")["items"][0]["uiCoverage"]
    assert coverage["status"] == "full" and len(coverage["links"]) == 2
    assert call("GET", f"function-test-suites/{suite}/cases?uiCoverage=full")["total"] == 1
    call("PATCH", f"function-test-cases/{fc}", dict(title="登录变更"))
    assert call("GET", base + "/summary")["needsReviewCount"] == 2
    assert call("GET", base + "?bindingStatus=needs_review")["total"] == 2
    assert call("GET", f"function-test-cases/{fc}")["uiCoverage"]["links"][0]["needsReview"]
    reviewed = call("POST", url + "/review")
    assert reviewed["reviewedAt"] and not reviewed["needsReview"]
    call(
        "POST",
        f"projects/{pid}/function-test-cases/batch-invalidation",
        dict(caseIds=[fc], invalidated=True),
    )
    assert "已失效" in call("POST", url + "/review")["reviewReason"]
    call("DELETE", url)
    assert call("GET", f"function-test-cases/{fc}")["uiCoverage"]["status"] == "partial"
    call("DELETE", f"function-test-cases/{fc}")
    assert call("GET", f"ui-test-cases/{other}")["functionLinks"] == []


def test_suite_items_reused_ordered_and_filtered(library):
    _, pid, _, call = library
    base = f"projects/{pid}/ui-test-cases"
    ids = [call("POST", base, dict(name=name, stepsJson=[]))["caseId"] for name in "ABC"]
    suites = [
        call("POST", f"projects/{pid}/ui-test-suites", dict(name=name))["suiteId"] for name in "XY"
    ]
    x, y = [f"ui-test-suites/{sid}" for sid in suites]
    items = call("POST", x + "/items", dict(caseIds=ids + [ids[0]]))
    assert (items["addedCount"], items["skippedCount"]) == (3, 1)
    call("POST", y + "/items", dict(caseIds=ids[:1]))
    assert call("GET", x)["itemCount"] == 3
    keys = [item["itemId"] for item in items["items"]]
    call("PUT", x + "/items/order", dict(itemIds=keys[:1]), 400)
    ordered = call("PUT", x + "/items/order", dict(itemIds=keys[::-1]))
    assert [row["caseId"] for row in ordered["items"]] == ids[::-1]
    call("PATCH", x + "/items/" + keys[0], dict(enabled=False))
    assert call("GET", y + "/items")["items"][0]["enabled"]
    assert call("GET", "ui-test-cases/" + ids[0])["suiteRefCount"] == 2
    call("POST", base + "/batch-invalidation", dict(caseIds=ids[1:2], invalidated=True))
    env = call(
        "POST",
        f"projects/{pid}/api-environments",
        dict(kind="ui", name="env", baseUrl="https://example.test"),
    )
    debug = call(
        "POST",
        f"ui-test-cases/{ids[0]}/debug-run",
        dict(environmentId=env["environmentId"], suiteId=suites[1]),
    )
    assert debug["suiteId"] == suites[1]
    run = call("POST", x + "/run", dict(environmentId=env["environmentId"]))
    assert run["totalCount"] == 1
    call("DELETE", x + "/items/" + keys[0])
    assert call("GET", "ui-test-cases/" + ids[0])["suiteRefCount"] == 1
    call("DELETE", y)
    assert call("GET", "ui-test-cases/" + ids[0])["suiteRefs"] == []
    call("DELETE", x)
    assert call("GET", base)["total"] == 3


def test_same_project_ownership_and_detachment(api, library):
    from support.api_assets import make_software_repository

    owner, pid, rid, call = library
    other = project(api, owner, name="other")
    foreign_requirement = requirement(api, owner, other)
    fc = make_case(api, owner, make_suite(api, owner, foreign_requirement))
    repo = make_software_repository(api, owner, pid)
    base = f"projects/{pid}/ui-test-cases"
    case = call(
        "POST", base, dict(name="A", stepsJson=[], softwareRepositoryId=repo, requirementId=rid)
    )
    path = "ui-test-cases/" + case["caseId"]
    assert (
        call("GET", base + "?softwareRepositoryId=" + repo)["items"][0]["softwareRepositoryName"]
        == "支付网关"
    )
    call("PATCH", path, dict(softwareRepositoryId="missing"), 404)
    call("PATCH", path, dict(requirementId=foreign_requirement), 400)
    call("POST", path + "/function-links", dict(functionCaseId=fc, coverage="full"), 404)
    sid = call("POST", f"projects/{other}/ui-test-suites", dict(name="other"))["suiteId"]
    call("POST", f"ui-test-suites/{sid}/items", dict(caseIds=[case["caseId"]]), 404)
    call("DELETE", "software-repositories/" + repo)
    call("DELETE", "requirements/" + rid)
    detail = call("GET", path)
    assert detail["softwareRepositoryId"] is None and detail["requirementId"] is None
    assert detail["suiteRefs"] == [] and detail["functionLinks"] == []


def test_frozen_ui_selection_and_partial_limitations():
    from types import SimpleNamespace

    from testing_agent.services.ui_generate_import import frozen_ui_items

    source = SimpleNamespace(
        content='[{"name":"A","stepsJson":[]},{"name":"B","stepsJson":[]}]',
        source_snapshot={
            "config": {
                "uiRecordedCases": {
                    "sourceRepository": {"softwareRepositoryId": "repo"},
                    "cases": [
                        {
                            "functionCaseId": "C1",
                            "functionCaseTitle": "注册",
                            "module": "帐号",
                            "status": "partial",
                            "replay": {"status": "success"},
                            "name": "B",
                            "coverage": "partial",
                            "limitations": ["仅桌面", "无短信"],
                        }
                    ],
                }
            },
        },
    )
    assert frozen_ui_items(source, ["B"]) == [
        dict(
            name="B",
            stepsJson=[],
            module="帐号",
            softwareRepositoryId="repo",
            bindings=[
                dict(
                    functionCaseId="C1",
                    functionCaseTitle="注册",
                    coverage="partial",
                    limitations="仅桌面；无短信",
                )
            ],
        )
    ]
