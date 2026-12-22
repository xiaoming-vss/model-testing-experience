"""Cross-check the built CLI's wire schemas in the two existing consumer environments."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "apps/cli"
CASES = ROOT / "tests/fixtures/agent_v1.json"


class AgentContract(unittest.TestCase):
    def test_functional_v2(self):
        cp = ROOT / "apps/control-plane"
        subprocess.run(
            ["python3", "scripts/sync_contract_copies.py", "--check"],
            cwd=ROOT,
            check=True,
        )
        with tempfile.TemporaryDirectory() as temp:
            binary = Path(temp) / "mtx"
            subprocess.run(
                ["go", "build", "-buildvcs=false", "-o", binary, "./cmd/mtx"],
                cwd=CLI,
                check=True,
            )
            subprocess.run(
                [
                    cp / ".venv/bin/python",
                    "-m",
                    "pytest",
                    "-q",
                    "-p",
                    "no:cacheprovider",
                    "-c",
                    cp / "pyproject.toml",
                    ROOT / "tests/fixtures/agent_functional_v2.py",
                ],
                cwd=cp,
                check=True,
                env=dict(
                    os.environ,
                    MTX_TEST_BINARY=str(binary),
                    PYTHONPATH=os.pathsep.join(map(str, (cp / "tests", cp / "src"))),
                ),
            )

    def test_shared_examples(self):
        subprocess.run(
            ["python3", "scripts/generate_agent_contract.py", "--check"],
            cwd=ROOT,
            check=True,
        )
        with tempfile.TemporaryDirectory() as temp:
            binary = Path(temp) / "mtx"
            subprocess.run(
                ["go", "build", "-buildvcs=false", "-o", binary, "./cmd/mtx"],
                cwd=CLI,
                check=True,
            )
            contract = json.loads(subprocess.check_output([binary, "schema", "--all"]))
            self.assertEqual(
                contract,
                json.loads((CLI / "internal/catalog/contract.json").read_text()),
            )
            schemas = contract["schemas"]
            for name, command in contract["commands"].items():
                self.assertEqual(
                    json.loads(subprocess.check_output([binary, "schema", name])),
                    command,
                )
                for kind in ("request", "response"):
                    schemas[f"{name}.{kind}"] = command[kind]
        cases = json.loads(CASES.read_text())
        self.assertEqual({key for key, valid, _ in cases if valid}, set(schemas))
        payload = json.dumps({"schemas": schemas, "cases": cases})
        for project, command in (
            ("control-plane", [".venv/bin/python", "-c", PYTHON_CHECK]),
            ("studio", ["node", "-e", NODE_CHECK]),
        ):
            with self.subTest(consumer=project):
                subprocess.run(
                    command,
                    cwd=ROOT / "apps" / project,
                    input=payload,
                    text=True,
                    check=True,
                )


PYTHON_CHECK = """
import sys, json
from jsonschema import Draft7Validator as Validator
payload = json.load(sys.stdin)
for name, valid, value in payload["cases"]:
    schema = payload["schemas"][name]
    Validator.check_schema(schema)
    if Validator(schema, format_checker=Validator.FORMAT_CHECKER).is_valid(value) != valid:
        raise ValueError(name, value)
"""

NODE_CHECK = """
const Ajv = require('ajv')
const ajv = new Ajv({format: 'full'})
const {schemas, cases} = JSON.parse(require('fs').readFileSync(0, 'utf8'))
for (const [name, valid, value] of cases) {
    if (ajv.validate(schemas[name], value) !== valid) {
        throw Error(name + ' ' + ajv.errorsText())
    }
}
"""
