import asyncio
from unittest import TestCase
from unittest.mock import AsyncMock

from testing_agent_ai_worker.config.models import UiGenerationConfig
from testing_agent_ai_worker.tasks.ui_case_generate.surface_browser import (
    BrowserUnavailable,
    SurfaceBrowser,
    mcp_arguments,
)
from testing_agent_ai_worker.tasks.ui_case_generate.surface_models import (
    Action,
    Locator,
    LoginField,
)


def browser(lines, note="账号 demo，密码 pass123，验证码 2468") -> SurfaceBrowser:
    instance = SurfaceBrowser(
        session=AsyncMock(),
        credentials={"url": "https://test.example.test", "loginNote": note},
        origin="https://test.example.test",
    )
    instance._call = AsyncMock(return_value="done")
    instance._code = AsyncMock(return_value="")
    instance._line = lambda ref: lines[ref]
    return instance


def login(*fields, ref="e9") -> Action:
    return Action(
        action="login",
        ref=ref,
        fields=[LoginField(ref=key, value=value) for key, value in fields],
    )


class SurfaceBrowserLoginTests(TestCase):
    def test_login_fills_every_field_named_by_the_model(self):
        instance = browser(
            {
                "e1": 'textbox "账号" [ref=e1]',
                "e2": 'textbox "密码" [ref=e2]',
                "e3": 'textbox "验证码" [ref=e3]',
                "e9": 'button "登录" [ref=e9]',
            }
        )
        asyncio.run(instance._login(login(("e1", "demo"), ("e2", "pass123"), ("e3", "2468"))))
        calls = instance._call.await_args_list
        self.assertEqual(
            [call.args for call in calls],
            [
                ("browser_type", {"target": "e1", "text": "demo"}),
                ("browser_type", {"target": "e2", "text": "pass123"}),
                ("browser_type", {"target": "e3", "text": "2468"}),
                ("browser_click", {"target": "e9"}),
            ],
        )
        self.assertEqual(
            instance._redact("demo / pass123 / 2468"),
            "<redacted> / <redacted> / <redacted>",
        )

    def test_login_note_is_redacted_from_observations(self):
        note = "账号 demo，密码 pass123"
        instance = browser({}, note=note)
        self.assertEqual(instance._redact(f"页面显示 {note}"), "页面显示 <redacted>")

    def test_line_accepts_frame_qualified_refs(self):
        instance = SurfaceBrowser(
            session=AsyncMock(),
            credentials={"url": "https://test.example.test", "loginNote": "x"},
            origin="https://test.example.test",
        )
        instance.snapshot = (
            "- generic [ref=f11e4]:\n"
            '  - button "返回首页" [ref=f11e16]\n'
            '  - textbox "请输入租户名" [ref=f11e20]\n'
        )
        self.assertIn("返回首页", instance._line("f11e16"))
        with self.assertRaises(BrowserUnavailable):
            instance._line("e16")
        with self.assertRaises(BrowserUnavailable):
            instance._line("登录")

    def test_login_is_rejected_without_matching_text_fields(self):
        instance = browser({"e1": 'link "帮助" [ref=e1]', "e9": 'button "登录" [ref=e9]'})
        with self.assertRaises(BrowserUnavailable):
            asyncio.run(instance._login(login(("e1", "demo"))))

    def test_login_only_runs_once(self):
        lines = {"e1": 'textbox "账号" [ref=e1]', "e9": 'button "登录" [ref=e9]'}
        instance = browser(lines)
        asyncio.run(instance._login(login(("e1", "demo"))))
        with self.assertRaises(BrowserUnavailable):
            asyncio.run(instance._login(login(("e1", "demo"))))


class SurfaceBrowserObservationTests(TestCase):
    def test_verify_many_returns_one_evidence_per_locator(self):
        instance = browser({})
        instance._code = AsyncMock(
            return_value=(
                '[{"matches":1,"tag":"button","label":"保存"},{"matches":0,"tag":"","label":""}]'
            )
        )
        result = asyncio.run(
            instance.verify_many(
                [
                    Locator(locatorType="css", locatorValue="button"),
                    Locator(locatorType="css", locatorValue="#missing"),
                ]
            )
        )
        self.assertEqual(
            result,
            [
                {"matches": 1, "tag": "button", "label": "保存"},
                {"matches": 0, "tag": "", "label": ""},
            ],
        )
        self.assertEqual(
            instance._code.await_args.args[1],
            {
                "items": [
                    {"type": "css", "value": "button"},
                    {"type": "css", "value": "#missing"},
                ]
            },
        )

    def test_verify_many_redacts_login_note_from_labels(self):
        instance = browser({}, note="账号 demo，密码 pass123")
        instance._code = AsyncMock(
            return_value='[{"matches":1,"tag":"input","label":"账号 demo，密码 pass123"}]'
        )
        result = asyncio.run(
            instance.verify_many([Locator(locatorType="css", locatorValue="input")])
        )
        self.assertEqual(result[0]["label"], "<redacted>")

    def test_inspect_returns_scope_truncation_and_controls(self):
        instance = browser({})
        instance._evaluate = AsyncMock(
            return_value={
                "scope": "dialog",
                "truncated": True,
                "controls": [{"tag": "button"}],
            }
        )
        self.assertEqual(
            asyncio.run(instance.inspect("项目详情")),
            {"scope": "dialog", "truncated": True, "controls": [{"tag": "button"}]},
        )
        self.assertEqual(instance._evaluate.await_args.args[1], {"marker": "项目详情"})
        self.assertIn("[role=heading]", instance._evaluate.await_args.args[0])
        self.assertIn(
            "a.marker ? dialogs.filter(titled).at(-1) : null",
            instance._evaluate.await_args.args[0],
        )
        self.assertIn("!el.closest('[role=dialog]')", instance._evaluate.await_args.args[0])

    def test_at_state_matches_route_template_and_marker(self):
        instance = browser({})
        instance._evaluate = AsyncMock(return_value=True)
        self.assertTrue(asyncio.run(instance.at_state("/projects/:id", "项目详情")))
        self.assertEqual(
            instance._evaluate.await_args.args[1],
            {
                "origin": "https://test.example.test",
                "path": "^/projects/[^/]+/?$",
                "marker": "项目详情",
            },
        )
        self.assertIn("[role=heading]", instance._evaluate.await_args.args[0])
        self.assertNotIn("document.body.innerText.includes", instance._evaluate.await_args.args[0])


class SurfaceBrowserArgumentsTests(TestCase):
    def test_arguments_confine_to_origin_and_ignore_https_when_configured(self):
        arguments = mcp_arguments(
            "https://dev.zikirobo.lan",
            UiGenerationConfig(browser_ignore_https_errors=True),
        )
        self.assertEqual(
            arguments[arguments.index("--allowed-origins") + 1],
            "https://dev.zikirobo.lan",
        )
        self.assertIn("--ignore-https-errors", arguments)

    def test_arguments_verify_https_by_default(self):
        arguments = mcp_arguments("https://dev.zikirobo.lan", UiGenerationConfig())
        self.assertNotIn("--ignore-https-errors", arguments)

    def test_arguments_use_explicit_executable_path(self):
        arguments = mcp_arguments(
            "http://test.example.test",
            UiGenerationConfig(browser_executable_path="/usr/bin/google-chrome"),
        )
        self.assertEqual(
            arguments[arguments.index("--executable-path") + 1],
            "/usr/bin/google-chrome",
        )
        self.assertNotIn("--browser", arguments)
