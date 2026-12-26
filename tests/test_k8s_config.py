"""Exercise the packaged Pod configuration path without a cluster or real credentials."""

import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

from scripts import manage
from tests.test_helm_charts import CHART_NAMES, ROOT, _template

try:
    import yaml
except ImportError:
    yaml = None


def fields(data, prefix=""):
    keys = set()
    for key, value in data.items():
        path = prefix + key
        if isinstance(value, dict):
            keys.update(fields(value, path + "."))
        else:
            keys.add(path)
    return keys


def initialize(template, command, credentials):
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root / "template").mkdir()
        (root / "runtime-config").mkdir()
        (name,) = template
        (root / "template" / name).write_text(template[name])
        python, isolated, flag, program = command
        assert (python, isolated, flag) == ("python", "-I", "-c")
        program = program.replace('Path("/', 'Path("')
        subprocess.run(
            [sys.executable, isolated, flag, program],
            cwd=root,
            env=credentials,
            capture_output=True,
            check=True,
        )
        result = root / "runtime-config" / name
        assert result.stat().st_mode & 0o777 == 0o600
        return tomllib.loads(result.read_text())


@unittest.skipUnless(shutil.which("helm") and yaml, "Helm and PyYAML required")
class RuntimeConfigTests(unittest.TestCase):
    def render(self, service, *options):
        return list(yaml.safe_load_all(_template(service, *options)))

    def configs(self, service, *options):
        docs = self.render(service, *options)
        maps = {d["metadata"]["name"]: d["data"] for d in docs if d["kind"] == "ConfigMap"}
        configs = []
        for doc in docs:
            if doc["kind"] not in ("Deployment", "StatefulSet", "Job"):
                continue
            spec = doc["spec"]["template"]["spec"]
            volumes = {v["name"]: v for v in spec["volumes"]}
            self.assertEqual(volumes["config"]["emptyDir"]["medium"], "Memory")
            template = maps[volumes["config-template"]["configMap"]["name"]]
            (init,) = spec["initContainers"]
            (main,) = spec["containers"]
            self.assertEqual(init["image"], main["image"])
            mounts = {v["name"]: v for v in main["volumeMounts"]}
            self.assertNotIn("config-template", mounts)
            self.assertTrue(mounts["config"]["readOnly"])
            self.assertEqual(mounts["config"].get("subPath", "local.toml"), next(iter(template)))
            credentials = {}
            for env in init["env"]:
                key = env["name"]
                self.assertEqual(
                    env["valueFrom"]["secretKeyRef"], {"name": "mtx-runtime", "key": key}
                )
                credentials[key] = key + '"\\\n$JWT_KEY ✨\x7f'
            config = initialize(template, init["command"], credentials)
            self.assertTrue(set(credentials.values()).issubset(leaves(config)))
            configs.append(config)
        self.assertTrue(configs)
        return configs

    def test_backend_config_fields_match_applications(self):
        example = manage._generate_nested(manage.read(ROOT / "config/platform.example.toml"))
        expected = manage.configurations(example, "docker")
        # Only configured explicitly in production (no local loopback fallback).
        expected["control-plane"].setdefault("perf_reports", {"trusted_write_urls": []})
        for service in CHART_NAMES:
            if service == "studio":
                continue
            with self.subTest(service=service):
                for config in self.configs(service):
                    self.assertEqual(fields(expected[service]), fields(config))
                    if service.endswith("-worker"):
                        token = config.get("platform", config.get("control_plane"))["worker_token"]
                        self.assertTrue(
                            token.startswith(
                                {
                                    "perf-worker": "PERF_WORKER_TOKEN",
                                    "integration-worker": "INTEGRATION_WORKER_TOKEN",
                                }.get(service, "WORKER_TOKEN")
                            )
                        )

    def test_scheduler_and_both_hooks_use_same_config(self):
        configs = self.configs(
            "control-plane",
            "--set",
            "scheduler.enabled=true,config.storage.s3.enabled=true",
            "--set",
            "config.agent_origin=https://mtx.example.com",
            "--set",
            "config.data.db.user.pool_timeout_seconds=15,config.data.db.user.pool_recycle_seconds=1200",
        )
        self.assertEqual(4, len(configs))
        for config in configs:
            self.assertEqual(configs[0], config)
            self.assertEqual(config["agent_origin"], "https://mtx.example.com")
            db = config["data"]["db"]["user"]
            self.assertEqual((db["pool_timeout_seconds"], db["pool_recycle_seconds"]), (15, 1200))
            self.assertTrue(db["dsn"].startswith("DATABASE_DSN"))
            self.assertTrue(config["storage"]["s3"]["secret_key"].startswith("S3_SECRET_KEY"))

    def test_pi_browser_overrides(self):
        (config,) = self.configs(
            "ai-worker",
            "--set",
            "config.agent.backend=pi",
            "--set",
            "config.ui_generation.browser_exploration_seconds=120,config.ui_generation.browser_use_vision=false,config.ui_generation.browser_use_max_steps=40",
            "--set",
            "config.ui_generation.browser_ignore_https_errors=true,config.ui_generation.browser_executable_path=/bin/browser",
        )
        self.assertEqual(config["agent"]["pi"]["thinking_level"], "max")
        ui = config["ui_generation"]
        self.assertEqual(ui["browser_exploration_seconds"], 120)
        self.assertIs(ui["browser_use_vision"], False)
        self.assertEqual(ui["browser_use_max_steps"], 40)
        self.assertIs(ui["browser_ignore_https_errors"], True)
        self.assertEqual(ui["browser_executable_path"], "/bin/browser")

    def test_invalid_rollout_and_legacy_values_are_rejected(self):
        for service, option in (
            ("control-plane", "config.api_interface_match.generation_enabled=true"),
            ("control-plane", "config.worker_protocol.strict_reads=true"),
            ("control-plane", "config.worker_protocol.strict_checkpoints=true"),
            ("control-plane", "config.worker_protocol.advertise_v1=true"),
            ("control-plane", "config.worker_protocol.signing_kid=test"),
            ("control-plane", "config.worker_protocol.verification_secret=INVALID"),
            ("control-plane", "config.worker_protocol.signing_kid=123"),
            ("control-plane", "config.security.jwt.key=old"),
            ("control-plane", "config.data.db.user.dsn=old"),
            ("ai-worker", "config.platform.worker_token=old"),
            ("api-ui-worker", "config.notifications.redis_url=old"),
            ("integration-worker", "config.control_plane.worker_token=old"),
            ("perf-worker", "configSecret=old"),
        ):
            with self.subTest(option=option), self.assertRaises(AssertionError):
                _template(service, "--set", option)

    def test_empty_redis_is_allowed_but_empty_token_fails_closed(self):
        docs = self.render("api-ui-worker")
        template = next(d["data"] for d in docs if d["kind"] == "ConfigMap")
        spec = next(d for d in docs if d["kind"] == "Deployment")["spec"]["template"]["spec"]
        command = spec["initContainers"][0]["command"]
        credentials = {"REDIS_URL": "", "WORKER_TOKEN": "synthetic-token"}
        config = initialize(template, command, credentials)
        self.assertEqual(config["notifications"]["redis_url"], "")
        credentials.update(REDIS_URL="sensitive-marker", WORKER_TOKEN="")
        with self.assertRaises(subprocess.CalledProcessError) as error:
            initialize(template, command, credentials)
        self.assertNotIn(b"sensitive-marker", error.exception.stderr + error.exception.stdout)
        self.assertIn(b"WORKER_TOKEN", error.exception.stderr)

    def test_studio_only_gets_configmap(self):
        docs = self.render("studio", "--set", "service.port=8081")
        spec = next(d for d in docs if d["kind"] == "Deployment")["spec"]["template"]["spec"]
        self.assertNotIn("initContainers", spec)
        self.assertEqual(spec["containers"][0]["ports"][0]["containerPort"], 80)
        self.assertIn("configMapRef", spec["containers"][0]["envFrom"][0])


def leaves(data):
    for value in data.values():
        if isinstance(value, dict):
            yield from leaves(value)
        elif isinstance(value, str):
            yield value
