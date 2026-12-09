"""Frozen request structure shared by the matched API stages."""

from collections.abc import Iterator
from typing import Any

from testing_agent_ai_worker.tasks.runtime_json import ModelContractError

PARAMETER_SECTIONS = {"headers": "headers", "path_params": "pathParams", "query": "query"}


def object_schema(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def required_keys(schema: dict, *, headers: bool = False) -> set[str]:
    fields = schema.get("required")
    normalize = str.lower if headers else str
    return (
        {normalize(key) for key in fields if isinstance(key, str)}
        if isinstance(fields, list)
        else set()
    )


def property_schema(schema: dict, key: str) -> Any:
    return object_schema(schema.get("properties")).get(key, schema.get("additionalProperties"))


def request_schemas(definition: dict) -> dict:
    """Expose the frozen parameter requirements and structured body in extraction sections."""
    regions = {
        section: {
            "required": [
                row["name"]
                for row in definition[field]
                if row.get("required") or section == "path_params"
            ],
        }
        for section, field in PARAMETER_SECTIONS.items()
    }
    if body_section := {"json": "json", "form": "data"}.get(definition["bodyType"]):
        regions[body_section] = definition.get("bodySchema")
    return regions


def _structure(definition: Any) -> Any:
    if not isinstance(definition, dict):
        return definition if isinstance(definition, bool) else None
    shape = {key: definition[key] for key in ("type", "required") if key in definition}
    if isinstance(definition.get("properties"), dict):
        shape["properties"] = {
            key: _structure(value) for key, value in definition["properties"].items()
        }
    for key in ("items", "additionalProperties"):
        if key in definition:
            shape[key] = _structure(definition[key])
    return shape


def request_requirements(definition: dict) -> dict:
    """Project only structural schema information into the model prompt."""
    schemas = request_schemas(definition)
    return {
        "bodyType": definition["bodyType"],
        "bodySchema": _structure(schemas.get("json", schemas.get("data"))),
        **{section: schemas[section]["required"] for section in PARAMETER_SECTIONS},
    }


def validate_extracted_structure(value: Any, definition: Any, *, headers: bool = False) -> None:
    """Check frozen structure without deriving requirements from descriptor strings."""
    schema = object_schema(definition)
    required = required_keys(schema, headers=headers)
    normalize = str.lower if headers else str
    keys = {normalize(key) for key in value} if isinstance(value, dict) else set()
    if headers and isinstance(value, dict) and len(keys) != len(value):
        raise ModelContractError("冻结提取包含大小写重复的同名请求头")
    if schema.get("type") == "object" or "properties" in schema or required:
        if not isinstance(value, dict) or not required <= keys:
            raise ModelContractError("缺少冻结必传字段或对象结构不一致")
    if schema.get("type") == "array" or "items" in schema:
        if not isinstance(value, list):
            raise ModelContractError("冻结数组结构不完整")
    if isinstance(value, dict):
        if (
            schema.get("additionalProperties") is False
            and not value.keys() <= object_schema(schema.get("properties")).keys()
        ):
            raise ModelContractError("包含冻结定义之外的字段")
        for key, item in value.items():
            validate_extracted_structure(item, property_schema(schema, key))
    elif isinstance(value, list):
        for item in value:
            validate_extracted_structure(item, schema.get("items"))


def request_fields(
    value: Any,
    definition: Any,
    *,
    headers: bool = False,
    pointer: str = "",
) -> Iterator[tuple[str, bool]]:
    """Enumerate removable object fields, including those inside array items."""
    schema = object_schema(definition)
    if isinstance(value, dict):
        required = required_keys(schema, headers=headers)
        for key, item in value.items():
            child = pointer + "/" + key.replace("~", "~0").replace("/", "~1")
            yield child, (key.lower() if headers else key) in required
            yield from request_fields(item, property_schema(schema, key), pointer=child)
    elif isinstance(value, list):
        for index, item in enumerate(value):
            yield from request_fields(item, schema.get("items"), pointer=f"{pointer}/{index}")
