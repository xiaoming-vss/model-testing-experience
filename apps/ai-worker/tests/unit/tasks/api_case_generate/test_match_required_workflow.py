import copy
import json
import unittest
from pathlib import Path

import yaml

from .test_match_integration import generate_response, load_capture, run_captured_stage

FIXTURE = Path(__file__).with_name("match_required_fields.json")


def _wire(stage, fixture, config=None):
    wire = load_capture(stage)
    wire["snapshot"]["run"]["interfaces"][0].update(fixture["interface"])
    if config is not None:
        wire["snapshot"]["configJson"] = json.dumps(config)
    return wire


def _design(fixture, key):
    design = json.loads(load_capture("generate")["snapshot"]["configJson"])["apiDesign"]
    endpoint = design["interfaces"][key]
    endpoint["path"] = fixture["interface"]["fullPath"]
    case = endpoint["cases"][0]
    case["id"] = "full"
    endpoint["cases"].append(
        {
            **case,
            "id": "minimum",
            "title": "最小请求",
            "patch": fixture["validMinimum"],
        }
    )
    for index, (section, path) in enumerate(fixture["negativeTargets"], 1):
        endpoint["cases"].append(
            {
                **case,
                "id": f"missing-{index}",
                "title": f"缺少必填字段 {index}",
                "category": "negative",
                "basis": {
                    "kind": "required",
                    "section": section,
                    "field": path,
                    "constraint": "required",
                },
                "patch": {section: [{"op": "remove", "path": path}]},
                "expected": {"statusClass": "4xx", "assertions": []},
            }
        )
    endpoint["uncovered"] = [
        {
            "kind": "required",
            "section": section,
            "field": path,
            "constraint": "required",
            "reason": "soft_cap",
        }
        for section, path in fixture["uncoveredTargets"]
    ]
    return {
        "apiDesign": design,
        "apiMatchDesignCoverage": {
            "schemaVersion": "api_match_design_coverage/1.0",
            "cases": [
                {"designCaseId": row["id"], "actionIds": ["create"], "constraintIds": []}
                for row in endpoint["cases"]
            ],
        },
    }


def _generated_rows(design):
    rows = yaml.safe_load(generate_response(design))
    for row in rows["cases"]:
        row.update(
            bodyType="json",
            headers={"X-Tenant": "tenant"},
            query={"region": "east", "expand": "detail"},
            bodyJson={
                "order": {
                    "customerId": "customer",
                    "note": "memo",
                    "items": [{"value": "a"}, {"value": "b"}],
                }
            },
        )
    _, minimum, missing_customer, missing_value, missing_header = rows["cases"]
    del minimum["query"]["expand"]
    del minimum["bodyJson"]["order"]["note"]
    del missing_customer["bodyJson"]["order"]["customerId"]
    del missing_value["bodyJson"]["order"]["items"][1]["value"]
    del missing_header["headers"]["X-Tenant"]
    return rows


class FrozenRequirementsWorkflowTests(unittest.TestCase):
    def test_positive_design_preserves_array_order_when_removing_optional_input(self):
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        items_schema = fixture["interface"]["bodySchema"]["properties"]["order"]["properties"][
            "items"
        ]
        items_schema["minItems"] = 1
        items_schema["items"]["properties"]["note"] = {"type": "string"}
        fixture["extraction"]["json"]["order"]["items"].append(
            {"value": "string", "note": "string"}
        )
        fixture["uncoveredTargets"].append(["json", "/order/items/2/value"])
        fixture["validMinimum"]["json"].append({"op": "remove", "path": "/order/items/2/note"})
        wire = _wire("api_design", fixture)
        key = wire["snapshot"]["run"]["interfaces"][0]["interfaceKey"]
        wire["snapshot"]["configJson"] = json.dumps({"apiExtraction": {key: fixture["extraction"]}})
        proposal = _design(fixture, key)
        endpoint = proposal["apiDesign"]["interfaces"][key]
        endpoint["cases"].append(
            {
                **endpoint["cases"][0],
                "id": "remove-sample-item-and-note",
                "title": "省略首条示例明细和剩余末条明细的备注",
                "patch": {
                    "json": [
                        {"op": "remove", "path": "/order/items/0"},
                        {"op": "remove", "path": "/order/items/1/note"},
                    ]
                },
            }
        )
        proposal["apiMatchDesignCoverage"]["cases"].append(
            {
                "designCaseId": endpoint["cases"][-1]["id"],
                "actionIds": ["create"],
                "constraintIds": [],
            }
        )
        _, _, client = run_captured_stage(wire, "api_design", lambda _: proposal)
        reviewed = client.patch.call_args.kwargs["json_body"]
        config = {**json.loads(reviewed["configJson"]), **json.loads(reviewed["resultSummaryJson"])}
        design = config["apiDesign"]
        ordered = yaml.safe_load(generate_response(design))["cases"][-1]
        baseline_design = copy.deepcopy(design)
        baseline_design["interfaces"][key]["cases"].pop()
        rows = _generated_rows(baseline_design)
        for row in rows["cases"]:
            rows_items = row["bodyJson"]["order"]["items"]
            rows_items.append({"value": "c"})
            if row["orderNo"] != 2:
                rows_items[-1]["note"] = "可选备注"
        ordered.update(
            headers={"X-Tenant": "tenant"},
            query={"region": "east"},
            bodyType="json",
            bodyJson={
                "order": {"customerId": "customer", "items": [{"value": "b"}, {"value": "c"}]}
            },
        )
        rows["cases"].append(ordered)
        generate_wire = _wire("generate", fixture, config)
        _, _, client = run_captured_stage(generate_wire, "generate", lambda _: yaml.safe_dump(rows))
        result = client.post.call_args.kwargs["json_body"]
        self.assertEqual(
            yaml.safe_load(result["resultYaml"])["cases"][-1]["bodyJson"], ordered["bodyJson"]
        )

        ordered["bodyJson"]["order"]["items"][1]["note"] = "可选备注"
        with self.assertRaisesRegex(ValueError, "补丁之外的字段"):
            run_captured_stage(generate_wire, "generate", lambda _: yaml.safe_dump(rows))

    def test_matching_rejects_case_insensitive_header_duplicates_at_extraction_and_recheck(self):
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        wire = _wire("interface_extract", fixture)
        key = wire["snapshot"]["run"]["interfaces"][0]["interfaceKey"]
        extraction = {
            key: {
                **fixture["extraction"],
                "headers": fixture["headerIdentity"]["duplicateExtraction"],
            }
        }
        with self.assertRaisesRegex(ValueError, "大小写重复的同名请求头"):
            run_captured_stage(wire, "interface_extract", lambda _: extraction)

        frozen_config = {"apiExtraction": extraction, **_design(fixture, key)}
        for stage in ("api_design", "generate"):
            with (
                self.subTest(stage=stage),
                self.assertRaisesRegex(ValueError, "大小写重复的同名请求头"),
            ):
                run_captured_stage(
                    _wire(stage, fixture, frozen_config),
                    stage,
                    lambda _: self.fail("duplicate frozen headers reached the model"),
                )

        wire["snapshot"]["run"].pop("apiMatchContext")
        _, _, client = run_captured_stage(wire, "interface_extract", lambda _: extraction)
        config = json.loads(client.patch.call_args.kwargs["json_body"]["configJson"])
        self.assertEqual(config["apiExtraction"], extraction)

    def test_matching_preserves_single_header_and_requires_negative_case_to_omit_it(self):
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        wire = _wire("interface_extract", fixture)
        key = wire["snapshot"]["run"]["interfaces"][0]["interfaceKey"]
        extraction = {key: fixture["extraction"]}
        _, _, client = run_captured_stage(wire, "interface_extract", lambda _: extraction)
        config = json.loads(client.patch.call_args.kwargs["json_body"]["configJson"])
        self.assertEqual(config["apiExtraction"][key]["headers"], {"x-tenant": "string"})

        design = _design(fixture, key)
        negative = design["apiDesign"]["interfaces"][key]["cases"][-1]
        headers = fixture["headerIdentity"]
        self.assertEqual(negative["patch"], headers["negativePatch"])
        _, _, client = run_captured_stage(
            _wire("api_design", fixture, config), "api_design", lambda _: design
        )
        reviewed = client.patch.call_args.kwargs["json_body"]
        config = {**json.loads(reviewed["configJson"]), **json.loads(reviewed["resultSummaryJson"])}
        wire = _wire("generate", fixture, config)
        rows = _generated_rows(config["apiDesign"])
        rows["cases"][-1]["headers"] = headers["validNegativeHeaders"]
        _, _, client = run_captured_stage(wire, "generate", lambda _: yaml.safe_dump(rows))
        generated = yaml.safe_load(client.post.call_args.kwargs["json_body"]["resultYaml"])
        self.assertEqual(generated["cases"][0]["headers"], {"X-Tenant": "tenant"})
        self.assertEqual(generated["cases"][-1]["headers"], {})

        rows["cases"][-1]["headers"] = headers["invalidNegativeHeaders"]
        with self.assertRaisesRegex(ValueError, "仍包含设计要求删除的同名请求头"):
            run_captured_stage(wire, "generate", lambda _: yaml.safe_dump(rows))

    def test_required_only_requests_do_not_need_a_minimum_variant(self):
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        fixture["interface"]["query"].pop()
        del fixture["interface"]["bodySchema"]["properties"]["order"]["properties"]["note"]
        del fixture["extraction"]["query"]["expand"]
        del fixture["extraction"]["json"]["order"]["note"]
        wire = _wire("api_design", fixture)
        key = wire["snapshot"]["run"]["interfaces"][0]["interfaceKey"]
        wire["snapshot"]["configJson"] = json.dumps({"apiExtraction": {key: fixture["extraction"]}})
        proposed = _design(fixture, key)
        proposed["apiDesign"]["interfaces"][key]["cases"].pop(1)
        proposed["apiMatchDesignCoverage"]["cases"].pop(1)
        _, _, client = run_captured_stage(wire, "api_design", lambda _: proposed)
        request = client.patch.call_args.kwargs["json_body"]
        self.assertEqual(request["stageStatus"], "waiting_review")

    def test_same_definition_governs_extraction_design_review_revision_and_generation(self):
        fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        wire = _wire("interface_extract", fixture)
        key = wire["snapshot"]["run"]["interfaces"][0]["interfaceKey"]
        model_extraction = {key: fixture["extraction"]}
        broken = copy.deepcopy(model_extraction)
        del broken[key]["json"]["order"]["items"][1]["value"]
        with self.assertRaisesRegex(ValueError, "冻结必传字段"):
            run_captured_stage(wire, "interface_extract", lambda _: broken)
        _, _, client = run_captured_stage(wire, "interface_extract", lambda _: model_extraction)
        config = json.loads(client.patch.call_args.kwargs["json_body"]["configJson"])
        self.assertEqual(config["apiExtraction"], model_extraction)

        proposed = _design(fixture, key)
        invalid = copy.deepcopy(proposed)
        invalid["apiDesign"]["interfaces"][key]["cases"][1]["patch"] = fixture["invalidPositive"]
        wire = _wire("api_design", fixture, config)
        with self.assertRaisesRegex(ValueError, "冻结必传字段"):
            run_captured_stage(wire, "api_design", lambda _: invalid)
        _, model, _ = run_captured_stage(wire, "api_design", lambda _: proposed)
        self.assertIn("apiMatchRequestRequirements", model.prompts[0][1])
        self.assertIn('"headers": ["X-Tenant"]', model.prompts[0][1])

        revision = {
            **config,
            "apiDesign": invalid["apiDesign"],
            "revisionInstruction": "修正最小请求",
        }
        _, model, client = run_captured_stage(
            _wire("api_design", fixture, revision),
            "api_design",
            lambda _: proposed,
        )
        self.assertIn("currentDesign", model.prompts[0][1])
        reviewed = client.patch.call_args.kwargs["json_body"]
        config = {**json.loads(reviewed["configJson"]), **json.loads(reviewed["resultSummaryJson"])}
        rows = _generated_rows(config["apiDesign"])
        _, _, client = run_captured_stage(
            _wire("generate", fixture, config),
            "generate",
            lambda _: yaml.safe_dump(rows),
        )
        result = client.post.call_args.kwargs["json_body"]
        generated = yaml.safe_load(result["resultYaml"])["cases"]
        self.assertEqual(len(generated), 5)
        self.assertNotIn("note", generated[1]["bodyJson"]["order"])
        self.assertNotIn("customerId", generated[2]["bodyJson"]["order"])
        self.assertEqual(generated[3]["bodyJson"]["order"]["items"], [{"value": "a"}, {}])
        self.assertEqual(generated[4]["headers"], {})

        # Historical reviewed designs are checked again before invoking a generator.
        config["apiDesign"] = invalid["apiDesign"]
        with self.assertRaisesRegex(ValueError, "冻结必传字段"):
            run_captured_stage(
                _wire("generate", fixture, config),
                "generate",
                lambda _: self.fail("invalid reviewed design reached the model"),
            )
