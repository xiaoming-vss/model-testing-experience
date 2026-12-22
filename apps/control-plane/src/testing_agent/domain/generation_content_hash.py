"""Stable, conservative content fingerprints for generated artifacts."""

import json
from hashlib import sha256

from testing_agent.domain.generation_json import parse_generation_json


def generation_content_hash(content: str, artifact_format: str) -> str:
    """Hash validated artifact content without mixing different formats.

    JSON key order and whitespace do not affect its fingerprint. Text and YAML
    retain all content other than line-ending representation; we do not infer
    YAML semantic equality or strip meaningful whitespace.
    """
    if artifact_format == "json":
        normalized = json.dumps(
            parse_generation_json(content),
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    elif artifact_format in {"text", "yaml"}:
        normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    else:
        raise ValueError("unsupported artifact format")
    digest = sha256(f"{artifact_format}\0{normalized}".encode()).hexdigest()
    return f"sha256:{digest}"
