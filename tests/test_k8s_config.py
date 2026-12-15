from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_k8s_config.py"

PLATFORM_TOML = """
[shared]
worker_token = "worker-token-000000000000000000"
integration_worker_token = "integration-token-000000000000"
perf_worker_token = "perf-token-0000000000000000000"
jwt_key = "jwt-key-0000000000000000000000"
integration_key = "integration-key-00000000000000"
integration_runtime_generation = "runtime-generation-000000000"

[database]
url = "mysql+asyncmy://user:pass@db.internal:3306/mtx"

[redis]
url = "redis://redis.internal:6379/0"

[control_plane.security.super_admin]
username = "admin"
email = "admin@example.com"
initial_password = "initial-password-000000000000"

[control_plane.integration_execution]
enabled = false

[control_plane.api_interface_match]
unified_config_enabled = true

[control_plane.storage.s3]
enabled = false

[ai_worker.agent]
backend = "nanobot"
"""

CONTROL_PLANE_VALUES = """
config:
  security:
    jwt:
      key: "jwt-key-0000000000000000000000"
    worker:
      key: "worker-token-000000000000000000"
    integration:
      key: "integration-key-00000000000000"
    integration_worker:
      key: "integration-token-000000000000"
    perf_worker:
      key: "perf-token-0000000000000000000"
    super_admin:
      username: "admin"
      email: "admin@example.com"
      initial_password: "initial-password-000000000000"
  integration_execution:
    enabled: false
  data:
    db:
      user:
        dsn: "mysql+asyncmy://user:pass@db.internal:3306/mtx"
  test_run_notifications:
    redis_url: "redis://redis.internal:6379/0"
  storage:
    s3:
      enabled: false
"""

AI_WORKER_VALUES = """
config:
  platform:
    worker_token: "worker-token-000000000000000000"
  agent:
    backend: "nanobot"
"""

API_UI_WORKER_VALUES = """
config:
  control_plane:
    worker_token: "worker-token-000000000000000000"
  notifications:
    redis_url: "redis://redis.internal:6379/0"
"""

INTEGRATION_WORKER_VALUES = """
config:
  control_plane:
    worker_token: "integration-token-000000000000"
"""


class K8sConfigCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.platform = self.root / "platform.toml"
        self.platform.write_text(PLATFORM_TOML, encoding="utf-8")
        self.values = self.root / "values"
        self.values.mkdir()
        self.write_values()

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def write_values(self, **overrides: str) -> None:
        files = {
            "control-plane-values.yaml": CONTROL_PLANE_VALUES,
            "ai-worker-values.yaml": AI_WORKER_VALUES,
            "api-ui-worker-values.yaml": API_UI_WORKER_VALUES,
            "integration-worker-values.yaml": INTEGRATION_WORKER_VALUES,
        }
        files.update(overrides)
        for name, content in files.items():
            (self.values / name).write_text(content, encoding="utf-8")

    def run_check(self) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                str(SCRIPT),
                "--platform-config",
                str(self.platform),
                "--values-dir",
                str(self.values),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_matching_values_pass(self) -> None:
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 failure(s)", result.stdout)

    def test_interface_configuration_flags_must_agree(self) -> None:
        self.write_values(**{
            "control-plane-values.yaml": CONTROL_PLANE_VALUES
            + "\n  api_interface_match:\n    unified_config_enabled: false\n"
        })
        result = self.run_check()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("unified_config_enabled differs from platform config", result.stdout)
        self.write_values(**{
            "control-plane-values.yaml": CONTROL_PLANE_VALUES
            + "\n  api_interface_match:\n    unified_config_enabled: true\n"
        })
        result = self.run_check()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_worker_protocol_strict_switches_require_advertisement(self) -> None:
        for name in ("strict_reads", "strict_checkpoints"):
            with self.subTest(switch=name):
                self.platform.write_text(
                    PLATFORM_TOML + f"\n[control_plane.worker_protocol]\n{name} = true\n",
                    encoding="utf-8",
                )
                self.write_values(
                    **{"control-plane-values.yaml": CONTROL_PLANE_VALUES
                       + f"\n  worker_protocol:\n    {name}: true\n"}
                )
                result = self.run_check()
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("Worker protocol strict switches require advertise_v1", result.stdout)

    def test_worker_protocol_signing_kid_and_secret_during_rollout(self) -> None:
        cases = (
            (False, "", "", None),
            (False, "", "worker-protocol-keys", None),
            (False, "current_2", "worker-protocol-keys", None),
            (True, "current_2", "worker-protocol-keys", None),
            (True, "", "worker-protocol-keys", "advertisement requires signing_kid"),
            (False, "current_2", "", "signing_kid requires verification_secret"),
            (False, "bad.kid", "worker-protocol-keys", "signing_kid has an invalid format"),
            (False, " ", "worker-protocol-keys", "signing_kid has an invalid format"),
            (False, "a" * 33, "worker-protocol-keys", "signing_kid has an invalid format"),
            (False, "current_2", "INVALID Secret", "verification_secret must be a valid Secret name"),
        )
        for advertise, kid, secret, error in cases:
            with self.subTest(advertise=advertise, kid=kid, secret=secret):
                flag = str(advertise).lower()
                self.platform.write_text(
                    PLATFORM_TOML
                    + f'\n[control_plane.worker_protocol]\nadvertise_v1 = {flag}\nsigning_kid = "{kid}"\n',
                    encoding="utf-8",
                )
                self.write_values(
                    **{
                        "control-plane-values.yaml": CONTROL_PLANE_VALUES
                        + "\n  worker_protocol:\n"
                        + f'    advertise_v1: {flag}\n    signing_kid: "{kid}"\n'
                        + f'    verification_secret: "{secret}"\n'
                    }
                )
                result = self.run_check()
                self.assertEqual(result.returncode, int(error is not None), result.stdout + result.stderr)
                if error is not None:
                    self.assertIn(error, result.stdout)

    def test_worker_protocol_checks_helm_yaml_types(self) -> None:
        cases = (
            ("0x20", '    signing_kid: 0x20\n', "signing_kid has an invalid format"),
            ("1e3", '    signing_kid: 1e3\n', "signing_kid has an invalid format"),
            ("1_000", '    signing_kid: 1_000\n', "signing_kid has an invalid format"),
            ("", '    verification_secret: on\n', "verification_secret must be a valid Secret name"),
            ("", "null", "worker_protocol must be a mapping"),
            ("", "~", "worker_protocol must be a mapping"),
            ("", "[]", "worker_protocol must be a mapping"),
            ("0x20", '    signing_kid: "0x20"\n    verification_secret: "on"\n', None),
            ("on", "    signing_kid: 'on'\n    verification_secret: 'worker-keys'\n", None),
            ("", '    verification_secret: "on"\n', None),
        )
        for kid, values, error in cases:
            with self.subTest(kid=kid, values=values):
                self.platform.write_text(
                    PLATFORM_TOML + f'\n[control_plane.worker_protocol]\nsigning_kid = "{kid}"\n',
                    encoding="utf-8",
                )
                if values.startswith(" "):
                    values = "\n" + values
                    if "verification_secret" not in values:
                        values += '    verification_secret: "worker-keys"\n'
                else:
                    values = f" {values}\n"
                self.write_values(
                    **{"control-plane-values.yaml": CONTROL_PLANE_VALUES + "\n  worker_protocol:" + values}
                )
                result = self.run_check()
                self.assertEqual(result.returncode, int(error is not None), result.stdout + result.stderr)
                if error is not None:
                    self.assertIn(error, result.stdout)

    def test_admin_password_the_control_plane_refuses_fails_the_check(self) -> None:
        # The service does not start without it, so an empty value is not "configured elsewhere".
        for password in ("", "short", "changeme", "test-jwt", "worker-token"):
            for side in ("control-plane values", "platform"):
                with self.subTest(password=password or "<empty>", side=side):
                    if side == "platform":
                        self.platform.write_text(
                            PLATFORM_TOML.replace(
                                "initial-password-000000000000", password
                            ),
                            encoding="utf-8",
                        )
                    else:
                        self.write_values(
                            **{
                                "control-plane-values.yaml": CONTROL_PLANE_VALUES.replace(
                                    "initial-password-000000000000", password
                                )
                            }
                        )
                    result = self.run_check()
                    self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn(f"Super admin initial_password: {side}", result.stdout)
                    self.assertNotIn("initial-password-000000000000", result.stdout)

    def test_template_defaults_pass(self) -> None:
        result = subprocess.run(
            [sys.executable, str(SCRIPT)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("0 failure(s)", result.stdout)

    def test_database_drift_fails(self) -> None:
        self.write_values(
            **{
                "control-plane-values.yaml": CONTROL_PLANE_VALUES.replace(
                    "db.internal:3306/mtx", "db.other:3306/mtx"
                )
            }
        )
        result = self.run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Database", result.stdout)

    def test_redis_drift_fails(self) -> None:
        self.write_values(
            **{
                "api-ui-worker-values.yaml": API_UI_WORKER_VALUES.replace(
                    "redis.internal:6379/0", "redis.other:6379/0"
                )
            }
        )
        result = self.run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Redis", result.stdout)

    def test_s3_enabled_drift_fails(self) -> None:
        self.write_values(
            **{
                "control-plane-values.yaml": CONTROL_PLANE_VALUES.replace(
                    "s3:\n      enabled: false", "s3:\n      enabled: true"
                )
            }
        )
        result = self.run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("S3", result.stdout)

    def test_worker_token_drift_fails_without_printing_secret(self) -> None:
        token = "worker-token-000000000000000000"
        self.write_values(
            **{
                "ai-worker-values.yaml": AI_WORKER_VALUES.replace(
                    token, "worker-token-different-00000000"
                )
            }
        )
        result = self.run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Worker token", result.stdout)
        self.assertNotIn(token, result.stdout)
        self.assertNotIn(token, result.stderr)

    def test_performance_token_drift_is_reported_without_values(self):
        token = "perf-token-0000000000000000000"
        self.write_values(**{"control-plane-values.yaml": CONTROL_PLANE_VALUES.replace(token, "other-token")})
        result = self.run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("Performance worker token", result.stdout)
        self.assertNotIn(token, result.stdout + result.stderr)

    def test_agent_backend_drift_fails(self) -> None:
        self.write_values(
            **{
                "ai-worker-values.yaml": AI_WORKER_VALUES.replace(
                    "backend: \"nanobot\"", "backend: \"pi\""
                )
            }
        )
        result = self.run_check()
        self.assertEqual(result.returncode, 1)
        self.assertIn("AI backend", result.stdout)


if __name__ == "__main__":
    unittest.main()
