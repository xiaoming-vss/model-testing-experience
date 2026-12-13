import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from testing_agent_ai_worker.agent.base import incomplete_output_error
from testing_agent_ai_worker.core.errors import UserFacingError
from testing_agent_ai_worker.tasks.api_case_generate.contracts import parse_extraction
from testing_agent_ai_worker.tasks.output_repair import generate_validated, parse_yaml
from testing_agent_ai_worker.tasks.retention import sweep_model_artifacts
from testing_agent_ai_worker.tasks.runtime_json import strict_json


class OutputRepairTests(unittest.IsolatedAsyncioTestCase):
    def test_sweep_continues_after_individual_artifact_deletion_failure(self):
        for relative in (
            "ui_surface/{i}/artifact.json",
            "ui_yaml/{i}/missing-review/attempt-0.json",
        ):
            with self.subTest(layout=relative), tempfile.TemporaryDirectory() as tmp:
                workspaces = Path(tmp)
                diagnostics = workspaces / "project-1" / "task-1" / "diagnostics"
                paths = [diagnostics / relative.format(i=i) for i in range(2)]
                for path in paths:
                    path.parent.mkdir(parents=True)
                    path.write_text("{}", encoding="utf-8")
                unlink = Path.unlink
                attempts = []

                def fail_first(target, *args, **kwargs):
                    if target in paths:
                        attempts.append(target)
                        if len(attempts) == 1:
                            raise PermissionError("PRIVATE_DIAGNOSTICS_PATH")
                    return unlink(target, *args, **kwargs)

                with (
                    patch.object(Path, "unlink", fail_first),
                    patch("testing_agent_ai_worker.tasks.retention.MAX_RETAINED_BYTES", 0),
                    self.assertLogs("testing_agent_ai_worker.tasks.retention", "WARNING") as logs,
                ):
                    sweep_model_artifacts(workspaces, datetime.now(UTC))
                self.assertEqual(len(attempts), 2)
                self.assertTrue(attempts[0].is_file())
                self.assertFalse(attempts[1].exists())
                self.assertIn("PermissionError", "\n".join(logs.output))
                self.assertNotIn("PRIVATE_DIAGNOSTICS_PATH", "\n".join(logs.output))

    def test_strict_json_rejects_exponent_overflow_and_hides_duplicate_key(self):
        for number in ("1e9999", "-1e9999", "NaN", "Infinity"):
            with self.subTest(number=number), self.assertRaisesRegex(ValueError, "非法 JSON 数值"):
                parse_extraction(
                    '{"example":{"path":"/","method":"GET","query":{"x":' + number + "}}}"
                )
        with self.assertRaises(ValueError) as error:
            strict_json('{"SECRET-MARKER":1,"SECRET-MARKER":2}')
        self.assertNotIn("SECRET-MARKER", str(error.exception))
        self.assertEqual({"value": 1e12}, strict_json('{"value":1e12}'))

    async def test_repair_returns_only_the_successful_parsed_result(self):
        calls = []

        async def validate(text):
            calls.append(text)
            return json.loads(text)

        raw, parsed = await generate_validated(
            stage="example",
            inputs="input",
            generate=Mock(side_effect=["invalid", "[1]"]),
            validate=validate,
        )
        self.assertEqual(calls, ["invalid", "[1]"])
        self.assertEqual((raw, parsed), ("[1]", [1]))

    async def test_backend_truncation_is_terminal_and_retained(self):
        generate = Mock(side_effect=incomplete_output_error("max_output_tokens"))
        validate = Mock()
        with tempfile.TemporaryDirectory() as tmp:
            diagnostics = Path(tmp) / "diagnostics"
            with self.assertRaisesRegex(UserFacingError, "截断"):
                await generate_validated(
                    stage="example",
                    inputs="input",
                    generate=generate,
                    validate=validate,
                    diagnostic_dir=diagnostics,
                )
            generate.assert_called_once()
            validate.assert_not_called()
            record = next(diagnostics.rglob("attempt-0.json"))
            self.assertEqual(json.loads(record.read_text())["code"], "output_truncated")
            self.assertTrue((record.parent / ".retain-until").is_file())

    async def test_validation_error_does_not_echo_yaml_token_or_untrusted_error(self):
        for validate in (parse_yaml, Mock(side_effect=ValueError("SECRET-MARKER"))):
            calls = []

            def generate(prompt):
                calls.append(prompt)
                return '"invalid escape \\SECRET-MARKER"'

            with self.assertRaises(UserFacingError) as error:
                await generate_validated(
                    stage="example", inputs="input", generate=generate, validate=validate
                )
            self.assertEqual(len(calls), 3)
            self.assertNotIn("SECRET-MARKER", str(error.exception))
            self.assertNotIn("SECRET-MARKER", calls[1].split("【校验问题】")[1])

    async def test_sweep_enforces_retention_capacity_and_cleans_legacy_module_copies(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspaces = Path(tmp)
            task = workspaces / "project-1" / "task-1"
            diagnostics = task / "diagnostics"
            legacy = task / "module-runs" / "old-module"
            legacy.mkdir(parents=True)
            old = (datetime.now(UTC) - timedelta(days=2)).timestamp()
            os.utime(legacy, (old, old))
            for _ in range(2):
                with self.assertRaises(UserFacingError):
                    await generate_validated(
                        stage="example",
                        inputs="input",
                        generate=lambda _prompt: "sensitive-" * 30_000,
                        validate=Mock(side_effect=ValueError("failed")),
                        diagnostic_dir=diagnostics,
                        max_repairs=0,
                    )
            records = list(diagnostics.rglob("attempt-0.json"))
            self.assertEqual(len(records), 2)
            self.assertTrue(all(json.loads(p.read_text())["diagnosticTruncated"] for p in records))

            now = datetime.now(UTC)
            with patch("testing_agent_ai_worker.tasks.retention.MAX_RETAINED_RUNS", 1):
                sweep_model_artifacts(workspaces, now)
            self.assertEqual(len(list(diagnostics.rglob("attempt-0.json"))), 1)
            self.assertFalse(legacy.exists())

            sweep_model_artifacts(workspaces, now + timedelta(days=2))
            self.assertEqual(list(diagnostics.rglob("attempt-0.json")), [])

    def test_legacy_surface_and_review_files_enter_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspaces = Path(tmp)
            diagnostics = workspaces / "project-1" / "task-1" / "diagnostics"
            surface = diagnostics / "ui_surface" / "old" / "artifact.json"
            review = diagnostics / "ui_yaml" / "batch-001" / "missing-review" / "attempt-0.json"
            for file in (surface, review):
                file.parent.mkdir(parents=True)
                file.write_text("{}", encoding="utf-8")
            now = datetime.now(UTC)
            sweep_model_artifacts(workspaces, now)
            self.assertFalse(surface.exists())
            self.assertTrue(review.exists())
            with patch("testing_agent_ai_worker.tasks.retention.MAX_RETAINED_BYTES", 1):
                sweep_model_artifacts(workspaces, now)
            self.assertFalse(review.exists())
