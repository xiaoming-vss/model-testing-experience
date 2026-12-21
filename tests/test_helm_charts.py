"""The six charts carry one copy of the shared helpers; these checks keep that true."""

import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHARTS = ROOT / "deploy" / "helm" / "charts"
CHART_NAMES = ("ai-worker", "api-ui-worker", "control-plane", "integration-worker", "perf-worker", "studio")


def _template(chart: str, *set_values: str) -> str:
    result = subprocess.run(
        ["helm", "template", "test", str(CHARTS / chart), *set_values],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(f"helm template {chart} failed:\n{result.stderr}")
    return result.stdout


class HelmChartTests(unittest.TestCase):
    def test_every_chart_carries_the_same_helpers(self):
        # Only the chart's own name may differ between the six copies.
        helpers = {
            chart: (CHARTS / chart / "templates" / "_helpers.tpl")
            .read_text(encoding="utf-8")
            .replace(chart, "CHART")
            for chart in CHART_NAMES
        }

        self.assertEqual(1, len(set(helpers.values())), "templates/_helpers.tpl drifted")

    def test_templates_only_include_their_own_helpers(self):
        # A copied block that still names another chart renders nothing or the wrong thing.
        for chart in CHART_NAMES:
            for path in sorted((CHARTS / chart / "templates").iterdir()):
                for name in re.findall(r'include "([^"]+)"', path.read_text(encoding="utf-8")):
                    self.assertTrue(
                        name.startswith(f"{chart}."),
                        f"{path.relative_to(ROOT)} includes {name}",
                    )

    @unittest.skipUnless(shutil.which("helm"), "helm is not installed")
    def test_every_chart_renders_with_its_defaults(self):
        # ai-worker keeps a stable per-replica identity, so it is a StatefulSet.
        workload = {"ai-worker": "StatefulSet", "perf-worker": "StatefulSet"}
        for chart in CHART_NAMES:
            with self.subTest(chart=chart):
                self.assertIn(f"kind: {workload.get(chart, 'Deployment')}", _template(chart))

    @unittest.skipUnless(shutil.which("helm"), "helm is not installed")
    def test_control_plane_migration_switch_gates_the_config_copy_too(self):
        enabled = _template("control-plane")
        disabled = _template("control-plane", "--set", "migration.enabled=false")

        self.assertIn("kind: ConfigMap", enabled.split("migrate-config-configmap.yaml")[1])
        # The copy only feeds the hook Job, so it must not outlive the switch either.
        self.assertNotIn("kind: ConfigMap", disabled.split("migrate-config-configmap.yaml")[1])

    @unittest.skipUnless(shutil.which("helm"), "helm is not installed")
    def test_control_plane_loads_lease_keys_from_referenced_secret(self):
        for advertise, kid in ((True, "key-v2"), (False, "key-v2"), (False, "")):
            with self.subTest(advertise=advertise, kid=kid):
                enabled = str(advertise).lower()
                rendered = _template(
                    "control-plane",
                    "--set", f"config.worker_protocol.advertise_v1={enabled}",
                    "--set", f"config.worker_protocol.strict_reads={enabled}",
                    "--set", f"config.worker_protocol.signing_kid={kid}",
                    "--set", "config.worker_protocol.verification_secret=shared-lease-keys",
                    "--set", "config.storage.s3.enabled=true",
                    "--set", "skillsSync.enabled=true",
                )
                self.assertIn(f'signing_kid = "{kid}"', rendered)
                self.assertIn(f"strict_reads = {enabled}", rendered)
                self.assertEqual(3, rendered.count("name: MTX_WORKER_LEASE_VERIFICATION_KEYS"))
                self.assertIn('name: "shared-lease-keys"', rendered)
                self.assertIn("key: verification-keys.json", rendered)
                self.assertNotIn("verification_keys =", rendered)

    @unittest.skipUnless(shutil.which("helm"), "helm is not installed")
    def test_control_plane_renders_interface_configuration_read_only_override(self):
        self.assertIn("unified_config_enabled = true", _template("control-plane"))
        rendered = _template(
            "control-plane", "--set", "config.api_interface_match.unified_config_enabled=false"
        )
        self.assertIn("unified_config_enabled = false", rendered)

    @unittest.skipUnless(shutil.which("helm"), "helm is not installed")
    def test_ai_worker_config_stays_inside_what_the_worker_reads(self):
        config = _template("ai-worker")

        # Every replica must answer under its own id: the control plane checks ownership by it.
        self.assertIn('worker_id = ""', config)
        self.assertIn("traceable_review_concurrency = 4", config)
        self.assertIn("traceable_review_global_concurrency = 4", config)
        self.assertNotIn("task_claim_path", config)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(shutil.which("helm"), "Helm is required")
class SchedulerDeploymentTests(unittest.TestCase):
    def test_independent_scheduler_is_not_selected_by_api_service(self):
        chart = _template("control-plane", "--set", "scheduler.enabled=true",
                          "--set", "scheduler.replicaCount=3")
        web, scheduler = [doc for doc in chart.split("---") if "kind: Deployment" in doc]
        self.assertIn('"--role", "api"', web)
        self.assertIn('"--role", "scheduler"', scheduler)
        self.assertIn("replicas: 3", scheduler)
        self.assertNotIn("containerPort:", scheduler)
        self.assertIn("app.kubernetes.io/name: control-plane-scheduler", scheduler)
        self.assertNotIn("app.kubernetes.io/name: control-plane-scheduler", web)
        self.assertNotIn('"--role"', _template("control-plane"))

    def test_performance_nodes_use_separate_volumes_and_external_token(self):
        rendered = _template("perf-worker", "--set", "existingSecret=mtx-perf-test",
                             "--set", "replicaCount=2")
        self.assertIn('name: "mtx-perf-test"', rendered)
        self.assertIn("replicas: 2", rendered)
        self.assertIn("volumeClaimTemplates:", rendered)
        self.assertIn("worker_token = $PERF_WORKER_TOKEN", rendered)
        self.assertIn('mode = "poll"', rendered)
