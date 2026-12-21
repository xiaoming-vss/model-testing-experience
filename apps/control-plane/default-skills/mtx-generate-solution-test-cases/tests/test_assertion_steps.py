import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from validate import read, validate


class StepTests(unittest.TestCase):
    def test_step_binding(self) -> None:
        data = read(ROOT / "assets/output-template.json")
        schema = read(ROOT / "references/output.schema.json")
        self.assertEqual([], validate(data, schema))
        case = data["cases"][0]
        for key, step in [("tp-1.a1", 0), ("tp-1.a1", 2), ("tp-1.a1", True), ("tp-1", 1)]:
            case["assertionSteps"] = {key: step}
            self.assertTrue(validate(data, schema))
