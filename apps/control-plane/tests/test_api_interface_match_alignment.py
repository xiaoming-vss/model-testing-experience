"""Check mechanical rules on matched artifacts at return and persisted use."""

import json
from copy import deepcopy
from pathlib import Path

import pytest
import yaml

from testing_agent.core.errors import AppError
from testing_agent.domain.generation_content_hash import generation_content_hash
from testing_agent.domain.generation_source_closure import SourceClosureError
from testing_agent.services.api_interface_match_outputs import (
    validate_confirmed_extraction,
    validate_design_coverage,
    validate_generated_sources,
    validate_saved_api_match_artifact,
)

FROZEN_REQUESTS = json.loads(
    (Path(__file__).parent / "fixtures/api-match-frozen-requests.json").read_text(encoding="utf-8")
)
REQUIRED_FIELDS = json.loads(
    (Path(__file__).parent / "fixtures/api-match-required-fields.json").read_text(encoding="utf-8")
)


@pytest.fixture
def matched_case():
    context = {
        "confirmationId": "confirmation",
        "scopeDigest": "digest",
        "interfaces": {
            "if_1": {"interfaceId": "interface", "recordVersion": 1, "actionIds": ["one", "two"]}
        },
        "scenarios": [
            {
                "actions": [
                    {"actionId": "one", "preconditions": [{"constraintId": "first"}]},
                    {"actionId": "two", "preconditions": [{"constraintId": "second"}]},
                ]
            }
        ],
    }
    source = {
        "apiMatchContext": context,
        "interfaces": [
            {
                "interfaceKey": "if_1",
                "method": "POST",
                "fullPath": "/orders",
                "bodyType": "json",
                "headers": [],
                "pathParams": [],
                "query": [{"name": "tenant", "required": True}],
                "bodySchema": {"required": ["order"]},
                "responseSchema": None,
            }
        ],
    }
    patch = {"json": [{"op": "replace", "path": "/order/quantity", "value": 2}]}
    design_case = {
        "id": "case",
        "title": "create",
        "intent": "create two orders",
        "patch": patch,
        "expected": {
            "statusClass": "2xx",
            "assertions": [
                {
                    "assertSource": "body_jsonpath",
                    "targetExpr": "$.created",
                    "comparator": "eq",
                    "expectedValue": "true",
                },
            ],
        },
    }
    coverage = {"designCaseId": "case", "actionIds": ["one"], "constraintIds": []}
    config = {
        "apiExtraction": {
            "if_1": {
                "method": "POST",
                "path": "/orders",
                "query": {"tenant": "字符串"},
                "json": {"order": {"quantity": "数字"}},
                "response": {"created": "布尔值"},
            }
        },
        "apiDesign": {
            "interfaces": {
                "if_1": {
                    "method": "POST",
                    "path": "/orders",
                    "cases": [design_case],
                }
            }
        },
        "apiMatchDesignCoverage": {
            "schemaVersion": "api_match_design_coverage/1.0",
            "cases": [coverage],
        },
    }
    summary = {
        "apiMatchCaseSources": {
            "schemaVersion": "api_match_case_sources/1.0",
            "cases": [
                {
                    **coverage,
                    "caseOrderNo": 1,
                    "interfaceKey": "if_1",
                    "interfaceId": "interface",
                    "recordVersion": 1,
                }
            ],
        }
    }
    row = {
        "orderNo": 1,
        "name": "create",
        "description": "create two orders",
        "method": "POST",
        "urlTemplate": "/orders",
        "bodyType": "json",
        "query": {"tenant": "A"},
        "bodyJson": {"order": {"quantity": 2}},
        "assertRules": [
            {"assertSource": "status_code", "comparator": "gte", "expectedValue": "200"},
            {"assertSource": "status_code", "comparator": "lt", "expectedValue": "300"},
            dict(design_case["expected"]["assertions"][0]),
        ],
    }
    return source, config, summary, row


def test_matched_case_alignment_and_per_action_gaps(matched_case):
    source, config, summary, row = matched_case
    content = yaml.safe_dump({"cases": [row]})
    validated = validate_generated_sources(summary, content, source, config)
    assert validated["coverageGaps"] == [
        {
            "interfaceKey": "if_1",
            "actionId": "one",
            "constraintId": "first",
            "code": "constraint_not_covered",
        },
        {"interfaceKey": "if_1", "actionId": "two", "code": "action_not_covered"},
        {
            "interfaceKey": "if_1",
            "actionId": "two",
            "constraintId": "second",
            "code": "constraint_not_covered",
        },
    ]
    assert validate_saved_api_match_artifact(
        "generate",
        content,
        {"source": source, "config": config},
        {"apiMatchCaseSources": validated},
    ) == {"apiMatchCaseSources": validated}


def test_match_unproved_constraint_keeps_coverage_gap(matched_case):
    source, config, summary, row = matched_case
    submitted = deepcopy(config["apiMatchDesignCoverage"])
    submitted["cases"][0]["constraintIds"] = ["first"]
    normalized = validate_design_coverage(
        {"apiMatchDesignCoverage": submitted},
        config["apiDesign"],
        source,
        config["apiExtraction"],
    )
    assert normalized["cases"][0]["constraintIds"] == []
    assert normalized["coverageGaps"][0]["constraintId"] == "first"
    with pytest.raises(SourceClosureError, match="source_stale"):
        validate_saved_api_match_artifact(
            "api_design",
            json.dumps(config["apiDesign"]),
            {"source": source, "config": config},
            {"apiMatchDesignCoverage": submitted},
        )
    summary["apiMatchCaseSources"]["cases"][0]["constraintIds"] = ["first"]
    with pytest.raises(AppError):
        validate_generated_sources(summary, yaml.safe_dump({"cases": [row]}), source, config)


def test_match_uses_frozen_required_fields_in_worker_fixture(matched_case):
    source, config, summary, row = matched_case
    definition = source["interfaces"][0]
    definition.update(REQUIRED_FIELDS["interface"])
    extracted = deepcopy(REQUIRED_FIELDS["extraction"])
    extracted["response"] = config["apiExtraction"]["if_1"]["response"]
    config["apiExtraction"]["if_1"] = extracted
    endpoint = config["apiDesign"]["interfaces"]["if_1"]
    endpoint["path"] = extracted["path"]
    design = endpoint["cases"][0]
    design["patch"] = REQUIRED_FIELDS["validMinimum"]
    row.update(
        urlTemplate=extracted["path"],
        headers={"X-Tenant": "tenant-fixture"},
        query={"region": "region-fixture"},
        bodyJson={"order": {"customerId": "fixture", "items": [{"value": "a"}, {"value": "b"}]}},
    )
    context = {"apiMatchDesignCoverage": config["apiMatchDesignCoverage"]}
    assert (
        validate_saved_api_match_artifact(
            "api_design",
            json.dumps(config["apiDesign"]),
            {"source": source, "config": config},
            context,
        )
        is not None
    )
    content = yaml.safe_dump({"cases": [row]})
    receipt = validate_generated_sources(summary, content, source, config)
    assert validate_saved_api_match_artifact(
        "generate", content, {"source": source, "config": config}, {"apiMatchCaseSources": receipt}
    ) == {"apiMatchCaseSources": receipt}
    design["patch"] = REQUIRED_FIELDS["invalidPositive"]
    with pytest.raises(AppError):
        validate_design_coverage(context, config["apiDesign"], source, config["apiExtraction"])


@pytest.mark.parametrize("mode", ["single", "duplicate", "remove", "retained", "duplicate_yaml"])
def test_match_headers_have_one_case_insensitive_identity(matched_case, mode):
    source, config, summary, row = matched_case
    source["interfaces"][0]["headers"] = [{"name": "X-Tenant", "required": True}]
    extraction = config["apiExtraction"]["if_1"]
    identity = REQUIRED_FIELDS["headerIdentity"]
    extraction["headers"] = REQUIRED_FIELDS["extraction"]["headers"]
    row["headers"] = {"X-Tenant": "synthetic-tenant"}
    if mode == "duplicate":
        extraction["headers"] = identity["duplicateExtraction"]
        with pytest.raises(AppError):
            validate_confirmed_extraction(config["apiExtraction"], source)
        with pytest.raises(SourceClosureError, match="source_stale"):
            validate_saved_api_match_artifact(
                "interface_extract", json.dumps(config["apiExtraction"]), {"source": source}, None
            )
    else:
        validate_confirmed_extraction(config["apiExtraction"], source)
    if mode in {"remove", "retained"}:
        design = config["apiDesign"]["interfaces"]["if_1"]["cases"][0]
        design["patch"] = identity["negativePatch"]
        design["expected"]["statusClass"] = "4xx"
        row["assertRules"][0]["expectedValue"] = "400"
        row["assertRules"][1]["expectedValue"] = "500"
        row["headers"] = identity[
            "validNegativeHeaders" if mode == "remove" else "invalidNegativeHeaders"
        ]
    if mode == "duplicate_yaml":
        row["headers"]["x-tenant"] = "synthetic-duplicate"
    content = yaml.safe_dump({"cases": [row]})
    if mode in {"duplicate", "retained", "duplicate_yaml"}:
        with pytest.raises(AppError):
            validate_generated_sources(summary, content, source, config)
        if mode == "retained":
            missing = yaml.safe_dump({"cases": [{**row, "headers": {}}]})
            receipt = validate_generated_sources(summary, missing, source, config)
            receipt["contentHash"] = generation_content_hash(content, "yaml")
            with pytest.raises(SourceClosureError, match="source_stale"):
                validate_saved_api_match_artifact(
                    "generate",
                    content,
                    {"source": source, "config": config},
                    {"apiMatchCaseSources": receipt},
                )
    else:
        receipt = validate_generated_sources(summary, content, source, config)
        assert validate_saved_api_match_artifact(
            "generate",
            content,
            {"source": source, "config": config},
            {"apiMatchCaseSources": receipt},
        ) == {"apiMatchCaseSources": receipt}


@pytest.mark.parametrize("case", FROZEN_REQUESTS["cases"], ids=lambda case: case["name"])
def test_match_shared_frozen_request_shapes(matched_case, case):
    source, config, summary, row = matched_case
    source["interfaces"][0]["bodySchema"] = FROZEN_REQUESTS["schema"]
    extraction = config["apiExtraction"]["if_1"]
    extraction["json"] = case.get("extraction", FROZEN_REQUESTS["extraction"])
    design = config["apiDesign"]["interfaces"]["if_1"]["cases"][0]
    design["patch"] = {"json": case.get("patch", [])}
    row["bodyJson"] = case["body"]
    if case.get("statusClass") == "4xx":
        design["expected"]["statusClass"] = "4xx"
        row["assertRules"][0]["expectedValue"] = "400"
        row["assertRules"][1]["expectedValue"] = "500"
    if case.get("acceptExtraction", True):
        validate_confirmed_extraction(config["apiExtraction"], source)
    else:
        with pytest.raises(AppError):
            validate_confirmed_extraction(config["apiExtraction"], source)
        with pytest.raises(SourceClosureError, match="source_stale"):
            validate_saved_api_match_artifact(
                "interface_extract", json.dumps(config["apiExtraction"]), {"source": source}, None
            )
    coverage_context = {"apiMatchDesignCoverage": config["apiMatchDesignCoverage"]}
    if not case.get("acceptDesign", True):
        with pytest.raises(AppError):
            validate_design_coverage(
                coverage_context, config["apiDesign"], source, config["apiExtraction"]
            )
        with pytest.raises(SourceClosureError, match="source_stale"):
            validate_saved_api_match_artifact(
                "api_design",
                json.dumps(config["apiDesign"]),
                {"source": source, "config": config},
                coverage_context,
            )
    content = yaml.safe_dump({"cases": [row]})
    if case["acceptRequest"]:
        receipt = validate_generated_sources(summary, content, source, config)
        assert validate_saved_api_match_artifact(
            "generate",
            content,
            {"source": source, "config": config},
            {"apiMatchCaseSources": receipt},
        ) == {"apiMatchCaseSources": receipt}
    else:
        with pytest.raises(AppError):
            validate_generated_sources(summary, content, source, config)


def test_matched_case_rejects_design_assertion_outside_frozen_response(matched_case):
    source, config, summary, row = matched_case
    row["assertRules"][2]["targetExpr"] = "$.unlisted"
    design_case = config["apiDesign"]["interfaces"]["if_1"]["cases"][0]
    design_case["expected"]["assertions"][0]["targetExpr"] = "$.unlisted"
    with pytest.raises(AppError):
        validate_generated_sources(summary, yaml.safe_dump({"cases": [row]}), source, config)


@pytest.mark.parametrize(
    "case_type",
    [
        "nested",
        "missing",
        "extra",
        "shift",
        "wrong_shift",
        "negative",
        "positive_remove",
        "restore",
    ],
)
def test_match_applies_patches_before_checking_nested_request(matched_case, case_type):
    source, config, summary, row = matched_case
    definition = source["interfaces"][0]
    extraction = config["apiExtraction"]["if_1"]
    design = config["apiDesign"]["interfaces"]["if_1"]["cases"][0]
    definition["bodySchema"]["properties"] = {
        "order": {
            "type": "object",
            "properties": {"customerId": {"type": "string"}, "quantity": {"type": "integer"}},
            "required": ["customerId"],
            "additionalProperties": False,
        }
    }
    extraction["json"]["order"]["customerId"] = "字符串（必传）"
    row["bodyJson"]["order"]["customerId"] = "customer"
    if case_type == "missing":
        del row["bodyJson"]["order"]["customerId"]
    elif case_type == "extra":
        extraction["json"]["order"]["inventedField"] = "字符串"
        row["bodyJson"]["order"]["inventedField"] = "unexpected"
    elif case_type in {"shift", "wrong_shift"}:
        extraction["json"]["order"]["values"] = ["a", "b"]
        definition["bodySchema"]["properties"]["order"]["properties"]["values"] = {"type": "array"}
        design["patch"]["json"].extend(
            [
                {"op": "replace", "path": "/order/values/1", "value": "x"},
                {"op": "remove", "path": "/order/values/0"},
            ]
        )
        row["bodyJson"]["order"]["values"] = ["x" if case_type == "shift" else "b"]
    elif case_type in {"negative", "positive_remove", "restore"}:
        design["patch"]["json"] = [{"op": "remove", "path": "/order/customerId"}]
        if case_type == "restore":
            design["patch"]["json"].append(
                {"op": "add", "path": "/order/customerId", "value": "customer"}
            )
        else:
            del row["bodyJson"]["order"]["customerId"]
        if case_type == "negative":
            design["expected"]["statusClass"] = "4xx"
            row["assertRules"][0]["expectedValue"] = "400"
            row["assertRules"][1]["expectedValue"] = "500"

    content = yaml.safe_dump({"cases": [row]})
    if case_type in {"missing", "extra", "wrong_shift", "positive_remove"}:
        with pytest.raises(AppError):
            validate_generated_sources(summary, content, source, config)
    else:
        receipt = validate_generated_sources(summary, content, source, config)
        assert validate_saved_api_match_artifact(
            "generate",
            content,
            {"source": source, "config": config},
            {"apiMatchCaseSources": receipt},
        ) == {"apiMatchCaseSources": receipt}


@pytest.mark.parametrize(
    "difference", ["status", "disabled", "business", "patch", "required", "extra"]
)
def test_matched_case_rejects_different_request_or_assertion(matched_case, difference):
    source, config, summary, row = matched_case
    valid = validate_generated_sources(summary, yaml.safe_dump({"cases": [row]}), source, config)
    if difference == "status":
        row["assertRules"].pop(0)
    elif difference == "disabled":
        row["assertRules"][0]["enabled"] = False
    elif difference == "business":
        row["assertRules"][2]["expectedValue"] = "false"
    elif difference == "patch":
        row["bodyJson"]["order"]["quantity"] = True
    elif difference == "required":
        row["query"] = {}
    else:
        row["query"]["extra"] = "unexpected"
    content = yaml.safe_dump({"cases": [row]})
    with pytest.raises(AppError):
        validate_generated_sources(summary, content, source, config)
    # Even with a matching receipt digest, old payloads must pass today's alignment checks.
    persisted = deepcopy(valid)
    persisted["contentHash"] = generation_content_hash(content, "yaml")
    with pytest.raises(SourceClosureError, match="source_stale"):
        validate_saved_api_match_artifact(
            "generate",
            content,
            {"source": source, "config": config},
            {"apiMatchCaseSources": persisted},
        )
