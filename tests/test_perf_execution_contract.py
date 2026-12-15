"""Pass real control-plane generated cases to an independently installed Perf Worker."""

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PerfExecutionContract(unittest.TestCase):
    def test_generated_cases_compile(self):
        producer = ROOT / "apps/control-plane/.venv/bin/python"
        consumer = ROOT / "apps/perf-worker/.venv/bin/python"
        if not producer.exists() or not consumer.exists():
            self.skipTest("Install control-plane and perf-worker dev environments first")
        cases = subprocess.check_output(
            [producer, "-I", "-c", """
from pathlib import Path
import json
from testing_agent.domain.perf_generation import assemble_cases
from testing_agent.services.perf_case_spec import parse_case_yaml

def sample(name):
    return json.loads(Path("docs/records/2026-12-14-perf-skills", name + ".json").read_text())

assets = assemble_cases(sample("5-caseInput"), sample("6-cases"))
print(json.dumps([parse_case_yaml(json.dumps(case)) for case in assets]))
"""],
            cwd=ROOT, timeout=30,
        )
        versions = subprocess.check_output(
            [consumer, "-I", "-c", """
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from testing_agent_perf_worker.compiler.compiler import compile_run_spec
from testing_agent_perf_worker.contracts.spec import RunSpec
from testing_agent_perf_worker.core.config import Settings

versions = []
for asset in json.load(sys.stdin):
    snapshot = json.loads(Path("apps/perf-worker/tests/fixtures/snapshot.json").read_text())
    snapshot.update(asset)
    snapshot["limits"]["maxDurationSeconds"] = 86400
    with TemporaryDirectory() as tmp:
        directory = Path(tmp)
        compile_run_spec(RunSpec.model_validate(snapshot), directory, directory, Settings())
        versions.append(json.loads((directory / "plan.json").read_text())["planVersion"])
print(json.dumps(versions))
"""],
            input=cases, cwd=ROOT, timeout=30,
        )
        self.assertEqual(json.loads(versions), ["1.0", "1.1"])
