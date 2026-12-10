import json
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from testing_agent_ai_worker.agent.base import AgentResult
from testing_agent_ai_worker.config.models import UiGenerationConfig
from testing_agent_ai_worker.models.execution import TaskReporter
from testing_agent_ai_worker.tasks.ui_case_generate import surface
from testing_agent_ai_worker.tasks.ui_case_generate.surface_browser import BrowserUnavailable


def source_surface(*, pages=None, containers=None, controls=None, interactions=None):
    pages = pages or [
        {
            "pageId": "page-projects",
            "route": "/projects",
            "componentFile": "src/Projects.tsx",
            "title": "项目列表",
            "sourceRef": "src/Projects.tsx:10",
        }
    ]
    controls = controls or [
        {
            "controlId": "create-project",
            "pageId": "page-projects",
            "containerId": "",
            "sourceRef": "src/Projects.tsx:20",
            "controlType": "button",
            "semanticName": "新建项目",
            "visibleText": "新建项目",
            "role": "button",
            "uniqueness": "unknown",
            "locatorCandidates": [
                {
                    "locatorType": "css",
                    "locatorValue": 'button[data-testid="create"]',
                    "evidenceType": "source",
                    "confirmed": False,
                    "sourceRef": "src/Projects.tsx:20",
                    "reason": "源码声明的 data-testid",
                }
            ],
        }
    ]
    return {
        "schemaVersion": "ui_test_surface/1.0",
        "app": {"framework": "react", "entryRoute": "/projects", "loginRoute": ""},
        "pages": pages,
        "containers": containers or [],
        "controls": controls,
        "feedback": [],
        "interactions": interactions or [],
        "unknowns": [],
        "inspectionCoverage": [
            {
                "area": "项目列表",
                "caseIds": ["C1"],
                "pageIds": [pages[0]["pageId"]],
                "componentFiles": [pages[0]["componentFile"]],
                "status": "inspected",
                "reason": "",
            }
        ],
        "evidenceIssues": [],
    }


class SurfaceInventoryTests(TestCase):
    def run_surface(
        self,
        *,
        surface_artifact=None,
        inspected=None,
        verify_match=1,
        settings=None,
        browser_error="",
        workspace=None,
        cases=None,
    ):
        artifact = surface_artifact or source_surface()
        requests = []
        progress, checkpoints = [], []
        task = SimpleNamespace(
            task_id="task",
            attempt_id="attempt",
            session_key="session",
            checking=False,
            config_json="{}",
            payload=SimpleNamespace(
                extra_instruction="",
                metadata={
                    "uiSurfaceMaterial": {"candidateId": "material", "content": {}},
                    "uiSurfaceBrowserUrl": "/browser",
                    "functionalCases": cases if cases is not None else [{"caseId": "C1"}],
                },
            ),
        )

        def get(path):
            requests.append(path)
            return {"url": "https://test.example.test", "loginNote": "fixture-login-note"}

        def skill_runner(**kwargs):
            inputs = json.loads(kwargs["input_text"].split("\n用户生成指令：")[0])
            Path(inputs["outputPath"]).write_text(
                json.dumps(artifact, ensure_ascii=False), encoding="utf-8"
            )
            return AgentResult(
                json.dumps({"artifactPath": inputs["outputPath"], "status": "written"}), "stop"
            )

        async def verify_many(locators):
            return [
                {"matches": verify_match, "tag": "button", "label": "新建项目"} for _ in locators
            ]

        @asynccontextmanager
        async def start(credentials, config):
            requests.append("playwright")
            if browser_error:
                raise BrowserUnavailable(browser_error)
            yield SimpleNamespace(
                credentials=credentials,
                observe=AsyncMock(return_value="snapshot"),
                at_state=AsyncMock(return_value=True),
                has_password_input=AsyncMock(return_value=False),
                inspect=AsyncMock(
                    return_value={
                        "scope": "page",
                        "truncated": False,
                        "controls": inspected
                        if inspected is not None
                        else [
                            {
                                "tag": "button",
                                "label": "新建项目",
                                "text": "新建项目",
                                "testId": "create",
                                "inDialog": False,
                            },
                            {
                                "tag": "button",
                                "label": "导出",
                                "text": "导出",
                                "testId": "export",
                                "inDialog": False,
                            },
                            {"tag": "div", "role": "none", "text": "容器"},
                            {"tag": "button", "label": "", "text": "", "inDialog": False},
                        ],
                    }
                ),
                verify_many=verify_many,
                apply=AsyncMock(),
                redact=lambda text: text,
            )

        with (
            TemporaryDirectory() as directory,
            patch.object(surface.SurfaceBrowser, "start", side_effect=start),
        ):
            root = Path(directory)
            (root / "src").mkdir()
            (root / "src" / "Projects.tsx").write_text("<div />")
            surface.execute_surface(
                task=task,
                source_root=root,
                workspace=workspace,
                config_path="cfg",
                progress_callback=TaskReporter(progress.append, checkpoints.append),
                get=get,
                settings=settings or UiGenerationConfig(),
                skill_runner=skill_runner,
            )
        self.assertEqual([update.stage_status for update in progress], ["running", "running"])
        self.assertEqual(len(checkpoints), 1)
        self.assertEqual(checkpoints[0].current_stage, "ui_surface")
        return requests, json.loads(checkpoints[0].intermediate_json_text)["uiSurface"]

    def test_source_surface_is_verified_and_runtime_controls_are_added(self):
        paths, artifact = self.run_surface()
        self.assertEqual(paths, ["/browser", "playwright"])
        self.assertEqual(artifact["schemaVersion"], "ui_test_surface/1.0")
        self.assertEqual(artifact["materialCandidateId"], "material")
        control = artifact["controls"][0]
        self.assertEqual(control["verification"]["status"], "confirmed")
        runtime = artifact["runtimeVerification"]["controls"]
        self.assertEqual([row["label"] for row in runtime], ["导出"])
        self.assertEqual(artifact["runtimeVerification"]["summary"]["runtimeControls"], 1)

    def test_ambiguous_source_locator_is_reported(self):
        _, artifact = self.run_surface(verify_match=2)
        self.assertEqual(artifact["controls"][0]["verification"]["status"], "ambiguous")

    def test_missing_source_locator_is_reported(self):
        _, artifact = self.run_surface(verify_match=0)
        self.assertEqual(artifact["controls"][0]["verification"]["status"], "missing")

    def test_overlay_without_marker_is_left_unverified(self):
        artifact = source_surface(
            containers=[
                {
                    "containerId": "dialog-1",
                    "pageId": "page-projects",
                    "kind": "dialog",
                    "title": "",
                    "semanticName": "",
                    "sourceRef": "src/Projects.tsx:30",
                    "locatorCandidates": [],
                }
            ]
        )
        artifact["controls"].append(
            {
                "controlId": "dialog-save",
                "pageId": "page-projects",
                "containerId": "dialog-1",
                "sourceRef": "src/Projects.tsx:31",
                "controlType": "button",
                "semanticName": "保存",
                "visibleText": "保存",
                "role": "button",
                "uniqueness": "unknown",
                "locatorCandidates": [],
            }
        )
        _, result = self.run_surface(surface_artifact=artifact)
        scope = next(
            row
            for row in result["runtimeVerification"]["scopes"]
            if row["containerId"] == "dialog-1"
        )
        control = next(row for row in result["controls"] if row["controlId"] == "dialog-save")
        self.assertFalse(scope["reached"])
        self.assertIn("容器缺少", scope["reason"])
        self.assertEqual(control["verification"]["status"], "not_checked")

    def test_browser_unavailable_keeps_source_surface(self):
        _, artifact = self.run_surface(browser_error="Playwright MCP 无法启动或打开测试页面")
        self.assertEqual(artifact["controls"][0]["verification"]["status"], "not_checked")
        scope = artifact["runtimeVerification"]["scopes"][0]
        self.assertFalse(scope["reached"])
        self.assertIn("Playwright MCP", scope["reason"])

    def test_login_popup_and_unlabeled_noise_are_not_added(self):
        _, artifact = self.run_surface(
            inspected=[
                {"tag": "div", "role": "dialog", "text": "整段弹窗文本", "inDialog": True},
                {"tag": "button", "label": "", "text": "", "inDialog": True},
                {
                    "tag": "button",
                    "label": "保存",
                    "text": "保存",
                    "testId": "save",
                    "inDialog": True,
                },
            ]
        )
        labels = [row["label"] for row in artifact["runtimeVerification"]["controls"]]
        self.assertNotIn("整段弹窗文本", labels)
        self.assertNotIn("", labels)

    def test_scope_limit_marks_remaining_scopes_not_checked(self):
        pages = [
            source_surface()["pages"][0],
            {
                "pageId": "page-detail",
                "route": "/detail",
                "componentFile": "src/Detail.tsx",
                "title": "详情",
                "sourceRef": "src/Detail.tsx:1",
            },
        ]
        artifact = source_surface(pages=pages)
        artifact["controls"].append(
            {
                "controlId": "save-detail",
                "pageId": "page-detail",
                "containerId": "",
                "sourceRef": "src/Detail.tsx:20",
                "controlType": "button",
                "semanticName": "保存",
                "visibleText": "保存",
                "role": "button",
                "uniqueness": "unknown",
                "locatorCandidates": [],
            }
        )
        _, result = self.run_surface(
            surface_artifact=artifact,
            settings=UiGenerationConfig(browser_max_states=1),
        )
        statuses = [row["reached"] for row in result["runtimeVerification"]["scopes"]]
        self.assertEqual(statuses, [True, False])
        self.assertEqual(result["controls"][1]["verification"]["status"], "not_checked")

    def test_success_leaves_no_surface_diagnostic_copy(self):
        with TemporaryDirectory() as workspace:
            _, artifact = self.run_surface(workspace=Path(workspace))
            path = Path(workspace) / "diagnostics" / "ui_surface" / "attempt" / "artifact.json"
            self.assertFalse(path.exists())
            self.assertFalse((Path(workspace) / "outputs" / "ui_surface_source.json").exists())
            self.assertEqual(artifact["schemaVersion"], "ui_test_surface/1.0")

    def test_skill_prompt_is_loaded_from_the_workspace(self):
        with TemporaryDirectory() as workspace:
            root = Path(workspace)
            prompts = root / "skills" / "mtx-verify-ui-surface" / "prompts"
            prompts.mkdir(parents=True)
            (prompts / "state-navigation.md").write_text("SKILL_MARKER", encoding="utf-8")
            self.assertEqual(
                surface._skill_prompt(root, "state-navigation.md", "fallback"),
                "SKILL_MARKER",
            )
            self.assertEqual(surface._skill_prompt(root, "missing.md", "fallback"), "fallback")

    def test_missing_functional_cases_is_rejected(self):
        with self.assertRaises(ValueError):
            self.run_surface(cases=[])
