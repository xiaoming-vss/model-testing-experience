"""Replay shared request fixtures with the pinned control-plane Python environment."""

import json
from pathlib import Path


def main() -> None:
    from testing_agent.core.errors import AppError
    from testing_agent.services.api_interface_match_request import validate_case_request

    fixtures = json.loads(Path(__file__).with_name("match_request_alignment.json").read_text())
    endpoint = {"method": "POST", "path": "/orders"}
    for fixture in fixtures:
        status = fixture.get("statusClass", "2xx")
        case = {
            "patch": {"json": fixture["patch"]},
            "expected": {"statusClass": status, "assertions": []},
        }
        extraction = {**endpoint, "json": fixture["extraction"]}
        definition = {
            "bodyType": "json",
            "bodySchema": fixture.get("schema"),
            "headers": [],
            "query": [],
        }
        row = {
            "urlTemplate": endpoint["path"],
            "bodyType": "json",
            "bodyJson": fixture["valid"],
            "assertRules": [
                {
                    "assertSource": "status_code",
                    "comparator": "gte",
                    "expectedValue": "200" if status == "2xx" else "400",
                },
                {
                    "assertSource": "status_code",
                    "comparator": "lt",
                    "expectedValue": "300" if status == "2xx" else "500",
                },
            ],
        }
        validate_case_request(row, case, endpoint, extraction, definition)
        row["bodyJson"] = fixture["invalid"]
        try:
            validate_case_request(row, case, endpoint, extraction, definition)
        except AppError:
            print(f"{fixture['name']}: accepted valid and rejected invalid YAML")
        else:
            raise AssertionError(f"{fixture['name']}: invalid YAML was accepted")


if __name__ == "__main__":
    main()
