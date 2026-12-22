import json
import shutil
import tempfile
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ContractCopyTests(unittest.TestCase):
    def test_check_reports_missing_package_marker_without_creating_it(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            script = root / "scripts/sync_contract_copies.py"
            script.parent.mkdir()
            shutil.copyfile(ROOT / "scripts/sync_contract_copies.py", script)
            group = {"canonical": "source", "targets": ["pkg/copy"], "ensure_init": ["pkg"]}
            script.with_name("contract-copies.json").write_text(json.dumps({"groups": [group]}))
            (root / "source").write_text("example")
            command = [sys.executable, str(script)]
            subprocess.run(command, check=True, capture_output=True)
            marker = root / "pkg/__init__.py"
            marker.unlink()
            result = subprocess.run([*command, "--check"], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("pkg/__init__.py", result.stderr)
            self.assertFalse(marker.exists())

    def test_contract_copies_are_synchronized(self):
        result = subprocess.run(
            [sys.executable, "scripts/sync_contract_copies.py", "--check"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)


if __name__ == "__main__":
    unittest.main()
