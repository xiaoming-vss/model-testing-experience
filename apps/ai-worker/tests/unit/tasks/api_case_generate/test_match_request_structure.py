import copy
import json
import unittest
from pathlib import Path

import yaml

from testing_agent_ai_worker.tasks.api_case_generate.generation_contract import (
    validate_generated_cases_object,
)
from testing_agent_ai_worker.tasks.api_case_generate.match_context import (
    validate_matched_extraction,
)

from .test_match_integration import generate_response, load_capture

ALIGNMENT = Path(__file__).with_name("match_request_alignment.json")


class MatchedRequestStructureTests(unittest.TestCase):
    def test_final_structure_operates_on_the_array_after_each_patch(self):
        for fixture in json.loads(ALIGNMENT.read_text()):
            with self.subTest(fixture=fixture["name"]):
                snapshot = load_capture("generate")["snapshot"]
                frozen = json.loads(snapshot["configJson"])
                interface = snapshot["run"]["interfaces"][0]
                key = interface["interfaceKey"]
                interface.update(bodyType="json", bodySchema=fixture.get("schema"))
                extraction, design = frozen["apiExtraction"], frozen["apiDesign"]
                extraction[key]["json"] = fixture["extraction"]
                case = design["interfaces"][key]["cases"][0]
                case["patch"] = {"json": fixture["patch"]} if fixture["patch"] else {}
                case["expected"]["statusClass"] = fixture.get("statusClass", "2xx")
                rows = yaml.safe_load(generate_response(design))
                row = rows["cases"][0]
                row.update(bodyType="json", bodyJson=fixture["valid"])
                validate_matched_extraction(extraction, [interface])
                validate_generated_cases_object(
                    rows, extraction, design, definitions={key: interface}
                )
                row["bodyJson"] = fixture["invalid"]
                with self.assertRaises(ValueError):
                    validate_generated_cases_object(
                        rows, extraction, design, definitions={key: interface}
                    )
                if fixture["name"] == "remove_one_required_array_item_field":
                    row["bodyJson"] = fixture["valid"]
                    case["expected"]["statusClass"] = "2xx"
                    with self.assertRaisesRegex(ValueError, "必传"):
                        validate_generated_cases_object(
                            rows, extraction, design, definitions={key: interface}
                        )
                if fixture["name"] == "replace_then_shift":
                    row["bodyJson"] = fixture["valid"]
                    case["patch"]["json"][0]["path"] = "/order/values/2"
                    with self.assertRaisesRegex(ValueError, "数组索引越界"):
                        validate_generated_cases_object(
                            rows, extraction, design, definitions={key: interface}
                        )

    def test_extraction_keeps_nested_required_request_and_response_schema(self):
        snapshot = load_capture("generate")["snapshot"]
        interface = snapshot["run"]["interfaces"][0]
        key = interface["interfaceKey"]
        item = {
            "type": "object",
            "required": ["value"],
            "additionalProperties": False,
            "properties": {"value": {"type": "string"}},
        }
        array = {"type": "array", "items": item}
        interface.update(
            bodyType="json",
            bodySchema={"required": ["items"], "properties": {"items": array}},
            responseSchema=array,
        )
        extraction = {
            key: {
                "method": "POST",
                "path": "/orders",
                "json": {"items": [{"value": "string (必传)"}]},
                "response": [{"value": "string"}],
            }
        }
        validate_matched_extraction(extraction, [interface])
        for section, broken in (
            ("json", {"items": [{}]}),
            ("json", {"items": "array # description"}),
            ("json", {"items": [{"value": "string", "extra": "invented"}]}),
            ("response", [{}]),
            ("response", ["object # description"]),
        ):
            with self.subTest(section=section, broken=broken), self.assertRaises(ValueError):
                invalid = copy.deepcopy(extraction)
                invalid[key][section] = broken
                validate_matched_extraction(invalid, [interface])
