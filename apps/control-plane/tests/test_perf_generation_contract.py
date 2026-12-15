"""Offline compatibility checks for performance skill outputs."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from testing_agent.domain.perf_contract import validate, validate_shape
from testing_agent.domain.perf_generation import assemble_cases, build_input
from testing_agent.services.perf_case_spec import parse_case_yaml

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "docs/records/2026-12-14-perf-skills"


def sample(name):
    return json.loads((EXAMPLES / (name + ".json")).read_text())


def test_independent_runtime_artifacts_match():
    producer = ROOT / "apps/control-plane/src/testing_agent/domain"
    consumer = ROOT / "apps/ai-worker/src/testing_agent_ai_worker/tasks"
    for file in ("perf_contract.py", "perf_generation.schema.json"):
        assert (producer / file).read_bytes() == (consumer / file).read_bytes()
    assert json.loads((producer / "perf_generation.schema.json").read_text()) == sample("schema")


def test_root_interface_is_valid_but_protocol_relative_urls_are_rejected():
    src = sample("1-analysisInput")
    src["interfaces"][0]["fullPath"] = "/"
    validate_shape("analysisInput", src)
    src["interfaces"][0]["fullPath"] = "//example.invalid"
    with pytest.raises(ValueError, match="fullPath"):
        validate_shape("analysisInput", src)


def test_performance_samples_are_importable():
    for stage, before, after in [
        ("perf_scenarios", "1-analysisInput", "2-scenarios"),
        ("perf_plans", "3-planInput", "4-plans"),
        ("perf_cases", "5-caseInput", "6-cases"),
    ]:
        validate(stage, sample(before), sample(after))
    assets = assemble_cases(sample("5-caseInput"), sample("6-cases"))
    assert [item["specVersion"] for item in assets] == ["1.0", "1.1"]
    for item in assets:
        assert parse_case_yaml(yaml.safe_dump(item)) == item
    assert assets[1]["case"]["chains"][0]["steps"][1]["path"] == "/products/{{var.productId}}"


def test_dataset_names_are_chain_local():
    src = sample("5-caseInput")
    src["design"]["plans"][1]["datasets"].append(
        dict(
            key="sku",
            scenarioId="browse",
            columns=["id"],
            exclusive=True,
            strategy="unique_per_iteration",
            onExhausted="fail",
        )
    )
    value = sample("6-cases")
    value["cases"][1]["chains"][0]["steps"][0]["path"] += "?id={{data.id}}"
    mix = assemble_cases(src, value, {"mix:sku": "samples.csv"})[1]["case"]
    assert mix["data"][0]["source"] == "samples.csv"
    assert [c["dataNames"] for c in mix["chains"]] == [["sku"], []]
    value["cases"][1]["chains"][1]["steps"][0]["path"] += "?id={{data.id}}"
    with pytest.raises(ValueError, match="变量"):
        validate("perf_cases", src, value)


def test_rejects_unverified_lineage_and_invalid_load():
    src = sample("1-analysisInput")
    src["pins"] = []
    with pytest.raises(ValueError, match="源码"):
        validate("perf_scenarios", src, sample("2-scenarios"))
    plans = sample("4-plans")
    bad = deepcopy(plans)
    bad["plans"][1]["load"]["allocations"][0]["weightPct"] = 90
    with pytest.raises(ValueError, match="100"):
        validate("perf_plans", sample("3-planInput"), bad)


def test_library_keeps_separate_ids_for_matching_paths_in_two_repositories():
    rows = [
        dict(
            interfaceId=key,
            softwareRepositoryId=key,
            method="GET",
            fullPath="/status",
            query=[{"name": "id", "required": True}],
            responseSchema={"type": "object"},
        )
        for key in ("second", "first")
    ]
    value = build_input(
        "perf_scenarios", {"perfApiSource": {"interfaces": rows}}, {"extracting_text": {}}
    )
    assert [item["configKey"] for item in value["interfaces"]] == ["second", "first"]
    assert value["interfaces"][0]["config"]["query"] == rows[0]["query"]
    assert value["interfaces"][1]["config"]["responseSchema"] == rows[1]["responseSchema"]


def test_review_distinguishes_requests_from_indirect_and_unexplained_interfaces():
    from testing_agent.domain.perf_review import review

    src = sample("5-caseInput")
    value = sample("6-cases")
    api = src["interfaces"][0]
    api["config"]["security"] = [{"BearerAuth": []}]
    src["interfaces"].extend([{**api, "interfaceId": i} for i in ("unused", "backend")])
    src["analysis"]["gaps"].append(
        dict(subject="backend", reason="间接覆盖，后端转发", action="查指标")
    )
    value["cases"][0]["chains"][0]["steps"][0]["headers"] = {
        "Authorization": "Bearer {{env.PERF_BEARER_TOKEN}}"
    }
    report = review("perf_cases", src, value, [set(), {"PERF_BEARER_TOKEN"}])
    statuses = {r["id"]: r["status"] for r in report["interfaces"]}
    assert statuses["unused"] == "待补充" and statuses["backend"] == "间接覆盖"
    assert statuses[api["interfaceId"]] == "直接请求"
    assert report["matchingEnvironments"] == 1
    assert "缺少鉴权" in str(report["checks"])


def test_review_flags_business_timeouts_and_serial_read_write():
    from testing_agent.domain.perf_review import review

    src = sample("5-caseInput")
    plan = src["design"]["plans"][0]
    plan.update(
        name="50 读 + 10 写，200 Episode",
        targets=[dict(metric="p95_ms", origin="requirement", basis="material", value=300000)],
    )
    src["goals"] = [dict(id="material", text="5 分钟未收到心跳判超时")]
    value = sample("6-cases")
    value["cases"][0]["chains"][0]["steps"][0]["body"] = {"items": [{}]}
    result = str(review("perf_cases", src, value, [])["checks"])
    assert "比例" in result and "业务超时" in result and "数组" in result


def test_performance_repository_selection_is_unique():
    from testing_agent.schemas.generation_candidates import CandidateRunRequest

    with pytest.raises(ValueError, match="不可重复"):
        CandidateRunRequest(connection_id="llm", perf_repository_ids=["a", "a"])


def test_zero_target_is_not_a_stage_use_final_down():
    src = sample("3-planInput")
    value = sample("4-plans")
    stage = dict(target=1, rampSec=0, holdSec=10)
    value["plans"][0]["load"] = dict(model="staged_vus", stages=[stage], finalDownSec=1)
    validate("perf_plans", src, value)
    stage["target"] = 0
    with pytest.raises(ValueError, match="minimum|oneOf|anyOf"):
        validate("perf_plans", src, value)


def test_bearer_input_only_includes_a_placeholder():
    row = dict(
        interfaceId="a",
        softwareRepositoryId="svc",
        method="GET",
        fullPath="/",
        security=[{"token": []}],
        securitySchemes={"token": {"type": "http", "scheme": "bearer"}},
    )
    value = build_input(
        "perf_scenarios", {"perfApiSource": {"interfaces": [row]}}, {"extracting_text": {}}
    )
    assert value["interfaces"][0]["config"]["authHeader"] == "Bearer {{env.PERF_BEARER_TOKEN}}"


def test_review_detects_literal_credentials_without_returning_them():
    from testing_agent.domain.perf_review import review

    src = sample("5-caseInput")
    value = sample("6-cases")
    step = value["cases"][0]["chains"][0]["steps"][0]
    step["body"] = {"storageConfig": {"secretAccessKey": "do-not-echo"}}
    src["design"]["plans"][0]["name"] = "单并发"
    result = str(review("perf_cases", src, value, []))
    assert "凭据字段使用常量" in result and "do-not-echo" not in result
    step["body"] = {"storageConfig": {"secretAccessKey": "{{env.KEY}}"}}
    report = review("perf_cases", src, value, [{"KEY"}])
    assert "凭据字段使用常量" not in str(report)
    assert "KEY" in report["variables"]


def test_audit_preserves_content_identity_and_separates_readiness():
    import hashlib

    from testing_agent.domain.perf_audit import assessment
    from testing_agent.domain.perf_review import review

    value = sample("6-cases")
    src = sample("5-caseInput")
    rules = review("perf_cases", src, value, [])
    rules["preparation"] = [{"id": value["cases"][0]["planId"], "reason": "隔离写操作"}]
    rules["decisions"] = []
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    audit = dict(
        status="verified",
        digest=hashlib.sha256(raw.encode()).hexdigest(),
        count=2,
        changes=[],
        initial=[],
        remaining=[],
    )
    first = assessment("perf_cases", value, rules, audit)["items"][0]
    assert first["state"] == "pass"
    assert first["issues"][0]["kind"] == "prepare"
    value["cases"][0]["name"] = "edited"
    assert assessment("perf_cases", value, rules, audit)["status"] == "unreviewed"


def test_worker_and_platform_use_same_readiness_rules():
    producer = ROOT / "apps/control-plane/src/testing_agent/domain/perf_review.py"
    consumer = ROOT / "apps/ai-worker/src/testing_agent_ai_worker/tasks/perf_review.py"
    assert producer.read_bytes() == consumer.read_bytes()


async def test_perf_import_compares_editor_bindings_by_version_before_confirmation(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from sqlalchemy.ext.asyncio import AsyncSession

    from testing_agent.core.errors import AppError
    from testing_agent.services import perf_candidate_import as importer
    from testing_agent.services import test_data

    src = sample("5-caseInput")
    src["design"]["plans"][1]["datasets"].append(
        dict(
            key="sku",
            scenarioId="browse",
            columns=["id"],
            exclusive=True,
            strategy="unique_per_iteration",
            onExhausted="fail",
        )
    )
    value = sample("6-cases")
    value["cases"][1]["chains"][0]["steps"][0]["path"] += "?id={{data.id}}"
    source = SimpleNamespace(
        requirement_id="req",
        source_snapshot={"config": {"perfInput": src}},
        content=json.dumps(value),
    )
    bindings = {"mix:sku": "f1"}
    specs = assemble_cases(src, value, {"mix:sku": "samples.csv"})
    rows = [
        SimpleNamespace(
            case_id=str(i),
            name=spec["case"]["name"],
            suite_id="suite",
            order_no=i,
            invalidated_at=None,
            data_files_json=[],
            version=1,
            yaml="old",
        )
        for i, spec in enumerate(specs)
    ]
    rows[1].data_files_json = [
        dict(fileId="f1", filename="samples.csv", size=8, sha256="hash", testDataVersion=1)
    ]
    session = AsyncMock(spec=AsyncSession)
    session.scalar.return_value = SimpleNamespace(
        file_id="f1", filename="samples.csv", size=8, sha256="hash", content_type="text/csv"
    )
    monkeypatch.setattr(
        importer,
        "lock_performance_target",
        AsyncMock(return_value=(SimpleNamespace(project_id="p"), rows)),
    )
    monkeypatch.setattr(test_data, "shared_version", AsyncMock(return_value=1))
    await importer.apply_performance_import(session, source, "suite", "u", True, False, bindings)
    assert rows[1].version == 2
    rows[1].data_files_json[0]["testDataVersion"] = 2
    with pytest.raises(AppError, match="不同数据版本"):
        await importer.apply_performance_import(
            session, source, "suite", "u", False, True, bindings
        )
