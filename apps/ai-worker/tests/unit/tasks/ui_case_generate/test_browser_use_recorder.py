import asyncio
import json
import os
import tempfile
import unittest
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import yaml
from playwright.async_api import Error, async_playwright

from testing_agent_ai_worker.config.models import PiConfig, UiGenerationConfig
from testing_agent_ai_worker.models.task import LlmCredentials
from testing_agent_ai_worker.tasks.ui_case_generate import recorded_executor
from testing_agent_ai_worker.tasks.ui_case_generate.browser_use_recorder import BrowserUseRecorder
from testing_agent_ai_worker.tasks.ui_case_generate.browser_use_session import (
    GuardedPage,
    chromium_path,
)
from testing_agent_ai_worker.tasks.ui_case_generate.dom_locator_synthesizer import (
    replay_locator,
    synthesize_locator,
)
from testing_agent_ai_worker.tasks.ui_case_generate.recorded_executor import Recording, _row, _yaml
from testing_agent_ai_worker.tasks.ui_case_generate.recorded_guards import (
    Blocked,
    BrowserUnavailable,
)
from tests.unit.tasks.ui_case_generate.test_source_dispatch import _task

LABELS = ["自动AI标注", "语义标注", "2D标注", "3D标注", "深度信息"]
HTML = """<!doctype html><meta charset="utf-8">
<input type=password placeholder="密码"><input placeholder="租户">
<button onclick="this.innerText='已登录'">登录</button>
<button>保存</button><button>全部删除</button>
""" + "".join(
    f"""<div class="ant-form-item"><span>{label}</span>
    <div><button role="switch" id="rc-tabs-{i}-panel" aria-checked="{str(i != 4).lower()}"
    class="ant-switch{" ant-switch-checked" if i != 4 else ""}"
    onclick="this.setAttribute('aria-checked',this.getAttribute('aria-checked')!=='true')">
    <span> </span></button></div></div>"""
    for i, label in enumerate(LABELS)
)


def installed_browser(pw):
    try:
        path = chromium_path(pw.chromium)
    except BrowserUnavailable:
        raise unittest.SkipTest("local Chromium required") from None
    if not Path(path).is_file():
        raise unittest.SkipTest("local Chromium required")
    return path


class SynthesizerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        pw = await self.enterAsyncContext(async_playwright())
        browser = await pw.chromium.launch(executable_path=installed_browser(pw))
        self.addAsyncCleanup(browser.close)
        self.page = await browser.new_page()
        await self.page.set_content(HTML)

    async def verify(self, element, state=None, matches=True):
        result = await synthesize_locator(self.page, element, state)
        self.assertIs(result["actual_matches"], matches)
        locator = replay_locator(self.page, result["locatorType"], result["locatorValue"])
        self.assertEqual(await locator.count(), int(matches))
        if matches:
            self.assertTrue(await locator.evaluate("(el,expected)=>el===expected", element))
        return result

    async def test_anchored_switches(self):
        switches = await self.page.get_by_role("switch").element_handles()
        self.assertEqual(len(switches), len(LABELS))
        for label, element in zip(LABELS, switches):
            with self.subTest(label=label):
                simple = await self.verify(element)
                self.assertEqual(simple["locatorType"], "xpath")
                self.assertIn(label, simple["locatorValue"])
                checked = await self.verify(element, "checked", label != "深度信息")
                self.assertIn("@aria-checked='true'", checked["locatorValue"])
        await self.verify(switches[-1], "unchecked")
        await switches[1].click()
        result = await self.verify(switches[1], "unchecked")
        self.assertIn("语义标注", result["locatorValue"])
        self.assertIn("@aria-checked='false'", result["locatorValue"])
        button = await self.verify(await self.page.get_by_text("登录").element_handle())
        self.assertEqual(button["locatorValue"], '{"role":"button","name":"登录","exact":true}')

    async def test_replay_semantics_and_state_fallbacks(self):
        await self.page.set_content("""
        <input data-testid="user" placeholder="username">
        <input data-test-id="alt"><input placeholder="unique">
        <label for="age">年龄</label><input id="age">
        <button id="alpha">Alpha</button><button>Alphabet</button>
        <input type=checkbox id="agree" checked>
        <div class="el-switch is-checked"><span>开</span></div>
        <div class="ant-switch"></div><span role="switch"></span>
        """)
        nodes = await self.page.query_selector_all("input,button,div,span[role]")
        for node, kind in zip(nodes, ["test_id", "css", "placeholder", "label", "role", "role"]):
            self.assertEqual((await self.verify(node))["locatorType"], kind)
        for node in nodes[6:8]:
            await self.verify(node, "checked")
            await self.verify(node, "unchecked", False)
        await self.verify(nodes[8], "unchecked")
        with self.assertRaises(Blocked):
            await synthesize_locator(self.page, nodes[-1], "checked")

    async def test_inner_icons_replay_on_the_exact_interactive_control(self):
        await self.page.set_content("""
        <button><i></i>进入</button><button>进入详情</button>
        <div role="menuitem"><svg><path/></svg><span>视频采集</span></div>
        <div role="menuitem">视频采集统计</div>
        <span>独立文本</span>
        """)
        for selector, role, name in [
            ("i", "button", "进入"),
            ("svg", "menuitem", "视频采集"),
            ("path", "menuitem", "视频采集"),
            ("div span", "menuitem", "视频采集"),
        ]:
            with self.subTest(selector=selector):
                icon = await self.page.query_selector(selector)
                loc = await synthesize_locator(
                    self.page, icon, role="img", name="图标", promote_control=True
                )
                self.assertEqual(loc["locatorType"], "role")
                self.assertEqual(
                    json.loads(loc["locatorValue"]), {"role": role, "name": name, "exact": True}
                )
                replay = replay_locator(self.page, loc["locatorType"], loc["locatorValue"])
                self.assertEqual(await replay.all_inner_texts(), [name])
                self.assertTrue(await replay.evaluate("(el,icon) => el.contains(icon)", icon))
        await self.verify(await self.page.query_selector("body > span"))

    async def test_role_exact_disambiguates_prefix_overlapping_menuitems(self):
        await self.page.set_content("""
        <div role="menuitem">视频采集统计</div>
        <div role="menuitem">视频采集</div>
        """)
        items = await self.page.query_selector_all("[role=menuitem]")
        loc = await self.verify(items[1])
        self.assertEqual(loc["locatorType"], "role")
        self.assertEqual(loc["locatorValue"], '{"role":"menuitem","name":"视频采集","exact":true}')
        matched = await replay_locator(
            self.page, loc["locatorType"], loc["locatorValue"]
        ).all_inner_texts()
        self.assertEqual(matched, ["视频采集"])


def fixture(test, base="https://example.org", settings=None):
    task = _task(
        metadata=dict(
            uiWorkflowVersion="ui_recorded/1.0",
            uiEnvironment=dict(
                environmentId="env",
                environmentName="local",
                baseUrl=base,
                variableNames=["password", "tenant"],
            ),
            uiEnvVariablesResolveUrl="/resolve",
            uiDraftReplayUrl="/replay",
            sourceRepository={},
        )
    )
    task.bindings = []
    task.current_stage = "ui_yaml"
    task.payload.llm_credentials = LlmCredentials(
        "gpt-4o", "API-KEY-MARKER", "https://example.org/v1"
    )
    case = task.payload.metadata["functionalCases"][0]
    root = Path(test.enterContext(tempfile.TemporaryDirectory()))
    skill = root / "skills/mtx-record-ui-test-case"
    (skill / "prompts").mkdir(parents=True)
    for file in ["SKILL.md", "prompts/repair.md"]:
        (skill / file).write_text(file)
    client = Mock()
    client.post.return_value = {
        "values": {"password": "Secret42!", "tenant": "dev"},
        "secretNames": ["password"],
    }
    recording = Recording(
        task,
        client,
        settings or UiGenerationConfig(),
        root,
        "",
        AsyncMock(),
        None,
        PiConfig(),
    )
    return recording, case


class BrowserUseTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        pw = await self.enterAsyncContext(async_playwright())
        installed_browser(pw)

        async def serve(reader, writer):
            request = await reader.read(65536)
            if request.startswith(b"GET /redirect "):
                writer.write(
                    f"HTTP/1.1 302 Found\r\nLocation: {self.redirect}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode()
                )
                await writer.drain()
                writer.close()
                return
            if not request:
                writer.close()
                return
            writer.write(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\nConnection: close\r\n\r\n"
                + HTML.encode()
            )
            await writer.drain()
            writer.close()

        server = await self.enterAsyncContext(await asyncio.start_server(serve, "127.0.0.1", 0))
        base = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        self.recording, self.case = fixture(self, base)
        self.recording.login_variables = ["password"]
        self.recording.preview = Mock(enabled=True)
        self.case["content"]["steps"] = [
            dict(action="登录", expected="已登录"),
            dict(action="检查", expected="深度信息关闭。布局顺序"),
        ]
        self.row = _row(self.case)
        self.rec = BrowserUseRecorder(self.recording, self.case, self.row)

    async def test_repair_rechecks_locators_and_credentials_in_fresh_browser(self):
        steps = [
            dict(keyword="open", operationValue="{{baseUrl}}"),
            dict(
                keyword="input",
                locatorType="placeholder",
                locatorValue="密码",
                operationValue="{{password}}",
            ),
            dict(keyword="click", locatorType="css", locatorValue="#old"),
            dict(
                keyword="assert_visible",
                locatorType="text",
                locatorValue="已登录",
                operationValue="1000",
            ),
            dict(
                keyword="assert_text",
                locatorType="text",
                locatorValue="已登录",
                operationValue="已登录",
                comparator="eq",
            ),
        ]
        for order, step in enumerate(steps, 1):
            step.update(
                orderNo=order, stepName=step["keyword"], enabled=True, continueOnFailure=False
            )
        self.row["replay"]["failedStepOrder"] = 3
        self.recording.ask = AsyncMock(
            return_value=dict(locatorType="role", locatorValue="button::登录")
        )
        with patch.object(
            GuardedPage, "start", side_effect=AssertionError("unexpected agent session")
        ):
            await self.recording.repair(self.case, self.row, steps)
        self.assertEqual(steps[2]["locatorValue"], "button::登录")
        self.assertEqual(self.recording.mismatched_orders, set())
        self.assertEqual(steps[1]["operationValue"], "{{password}}")
        self.assertIn("Secret42!", self.recording.secrets)
        self.assertNotIn("Secret42!", str(self.recording.preview.mock_calls))
        self.recording.preview.emit_frame.assert_called()

    async def test_repair_rejects_ambiguous_and_unsafe_targets(self):
        for mode, selector, category in [
            ("read_only", "保存", "write_mode_required"),
            ("allow_write", "全部删除", "high_risk_action"),
            ("allow_write", "button", "locator_ambiguous"),
        ]:
            with self.subTest(mode=mode, selector=selector):
                self.recording.mode = mode
                steps = [
                    dict(keyword="open", operationValue="{{baseUrl}}"),
                    dict(keyword="click", locatorType="css", locatorValue="#old"),
                ]
                for order, step in enumerate(steps, 1):
                    step.update(
                        orderNo=order,
                        stepName=step["keyword"],
                        enabled=True,
                        continueOnFailure=False,
                    )
                self.row["replay"]["failedStepOrder"] = 2
                self.recording.ask = AsyncMock(
                    return_value=dict(
                        locatorType="css" if selector == "button" else "text", locatorValue=selector
                    )
                )
                with self.assertRaises(Blocked) as blocked:
                    await self.recording.repair(self.case, self.row, steps)
                self.assertEqual(blocked.exception.category, category)

    async def test_redirect_and_network_write_are_blocked(self):
        hits = []

        async def other(reader, writer):
            if await reader.read(1024):
                hits.append(True)
                writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
            writer.close()

        server = await self.enterAsyncContext(await asyncio.start_server(other, "127.0.0.1", 0))
        self.redirect = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}/"
        browser = self.rec.browser
        async with browser.start(self.recording.settings):
            await browser.page.goto(self.rec.base)
            await browser.page.evaluate("fetch('/save',{method:'POST'}).catch(()=>null)")
            self.assertEqual(browser.blocked.category, "write_mode_required")
            browser.blocked = None
            with self.assertRaises(Error):
                await browser.page.goto(self.rec.base + "/redirect")
            self.assertEqual(browser.blocked.category, "environment")
            self.assertEqual(hits, [])

    @asynccontextmanager
    async def indexed_page(self, html, selectors):
        browser = self.rec.browser
        async with browser.playwright_page(self.recording.settings):
            page = browser.page
            await page.set_content(html)

            @asynccontextmanager
            async def by_index(index):
                element = await page.query_selector(selectors[index])
                try:
                    yield element, dict(role="img", name="图标")
                finally:
                    await element.dispose()

            browser.element = by_index
            yield page

    async def test_badge_assertions_replay_on_the_badge(self):
        self.row["stepMapping"][0]["sourceExpected"] = "数量为5且可见"
        action = self.rec.tools().registry.execute_action
        async with self.indexed_page(
            "<button><span>保存</span><span>5</span></button>", ["span:last-child"]
        ) as page:
            args = dict(index=0, source_step_no=1, step_name="数量")
            text = await action(
                "assert_element_text",
                dict(**args, quote="数量为5", expected_text="5", comparator="eq"),
            )
            visible = await action("assert_element_visible", dict(**args, quote="且可见"))
            self.assertIsNone(text.error)
            self.assertIsNone(visible.error)
            self.assertFalse(self.rec.mismatched_orders)
            text_step, visible_step = self.row["stepsJson"]
            replay = replay_locator(page, text_step["locatorType"], text_step["locatorValue"])
            self.assertEqual(text_step["operationValue"], "5")
            self.assertEqual(await replay.text_content(), "5")
            replay = replay_locator(page, visible_step["locatorType"], visible_step["locatorValue"])
            self.assertTrue(await replay.is_visible())
            await page.locator("span:last-child").evaluate("el => el.hidden = true")
            self.assertFalse(await replay.is_visible())
            self.assertTrue(await page.locator("button").is_visible())

    async def test_click_keeps_distinct_or_interactive_children(self):
        html = """
        <button>详情<span class="close">×</span></button>
        <button><span role="button">打开</span></button>
        <button><span tabindex="0">更多</span></button>
        <button><span onclick="void 0">选项</span></button>
        <button><span>数量</span><span class="badge">5</span></button>
        <script>document.onclick = event => window.clicked = event.target</script>
        """
        selectors = [".close", "span[role]", "span[tabindex]", "span[onclick]", ".badge"]
        action = self.rec.tools().registry.execute_action
        async with self.indexed_page(html, selectors) as page:
            for index, selector in enumerate(selectors):
                with self.subTest(selector=selector):
                    result = await action("click", dict(index=index))
                    self.assertIsNone(result.error)
                    step = self.row["stepsJson"][-1]
                    replay = replay_locator(page, step["locatorType"], step["locatorValue"])
                    self.assertTrue(
                        await replay.evaluate(
                            "(el, sel) => el === window.clicked && el.matches(sel)", selector
                        )
                    )

    async def test_menu_click_uses_the_control_for_guard_preview_action_and_replay(self):
        html = """
        <div role="menuitem" style="width:500px"><svg width="16" height="16">
          <path d="M0 0H16V16H0Z"/></svg><span>视频采集</span></div>
        <script>document.onclick = event => window.clicked = event.target</script>
        """
        selectors = ["svg", "path", "span"]
        action = self.rec.tools().registry.execute_action
        browser = self.rec.browser
        async with self.indexed_page(html, selectors) as page:
            box = await page.get_by_role("menuitem").bounding_box()
            for index, selector in enumerate(selectors):
                with (
                    self.subTest(selector=selector),
                    patch.object(browser, "guard_action", wraps=browser.guard_action) as guard,
                ):
                    await page.evaluate("window.clicked = null")
                    result = await action("click", dict(index=index))
                    self.assertIsNone(result.error)
                    guard.assert_called_once_with("视频采集")
                    step = self.row["stepsJson"][-1]
                    self.assertNotIn("图标", step["stepName"])
                    self.assertEqual(step["locatorType"], "role")
                    self.assertEqual(
                        json.loads(step["locatorValue"]),
                        dict(role="menuitem", name="视频采集", exact=True),
                    )
                    replay = replay_locator(page, step["locatorType"], step["locatorValue"])
                    self.assertTrue(await replay.evaluate("el => el === window.clicked"))
                    self.assertEqual(self.recording.preview.emit_step.call_args.args[0]["box"], box)

    async def test_click_recovers_from_stale_index_and_detached_node(self):
        browser = self.rec.browser
        action = self.rec.tools().registry.execute_action
        self.recording.secrets.add("SECRET-MARKER")
        async with browser.playwright_page(self.recording.settings):
            await browser.page.set_content("<button>旧按钮</button>")
            detached = await browser.page.query_selector("button")
            await browser.page.set_content(
                "<button onclick=\"this.innerText='已进入'\">进入</button>"
            )
            current = await browser.page.query_selector("button")

            @asynccontextmanager
            async def by_index(index):
                if index == 1:
                    raise Blocked("locator_ambiguous", "失效 SECRET-MARKER")
                yield {2: detached, 3: current}[index], {}

            browser.element = by_index
            with self.assertLogs(BrowserUseRecorder.__module__, level="WARNING") as logs:
                for index in (1, 2):
                    result = await action("click", dict(index=index))
                    self.assertIsNone(browser.blocked)
                    self.assertFalse(result.is_done)
                    self.assertIn(f"索引 {index} 已失效或无法唯一定位", result.error)
                    self.assertEqual(self.row["stepsJson"], [])
            warnings = "\n".join(logs.output)
            self.assertIn(f"task_id={self.recording.task.task_id}", warnings)
            self.assertIn("失效 <redacted>", warnings)
            self.assertNotIn("SECRET-MARKER", warnings)
            self.assertIn("keyword=click index=2 state=None", warnings)
            result = await action("click", dict(index=3))
            self.assertIsNone(result.error)
            self.assertEqual(await current.inner_text(), "已进入")
            self.assertEqual([s["keyword"] for s in self.row["stepsJson"]], ["click"])

    async def test_three_consecutive_stale_clicks_stop_exploration(self):
        from browser_use.llm.views import ChatInvokeCompletion

        async def stale_click(messages, output_format, **kwargs):
            action = {"click": {"index": 999999}}
            return ChatInvokeCompletion(completion=output_format(action=[action]), usage=None)

        with (
            patch("browser_use.ChatOpenAI.ainvoke", side_effect=stale_click) as invoke,
            self.assertLogs(BrowserUseRecorder.__module__, level="WARNING") as logs,
            self.assertRaises(Blocked) as stopped,
        ):
            await self.rec.run()
        self.assertEqual(invoke.await_count, 3)
        self.assertEqual(sum("keyword=click index=999999" in line for line in logs.output), 3)
        self.assertEqual(stopped.exception.category, "environment")
        self.assertEqual([s["keyword"] for s in self.row["stepsJson"]], ["open"])

    async def test_agent_and_real_indexed_dom(self):
        from browser_use import ChatOpenAI
        from browser_use.llm.views import ChatInvokeCompletion

        actions = iter(
            [
                ("input", dict(text="<secret>password</secret>"), 0),
                ("input", dict(text="{{tenant}}"), 1),
                ("click", {}, 2),
                (
                    "assert_element_text",
                    dict(
                        source_step_no=1,
                        step_name="登录成功",
                        quote="已登录",
                        expected_text="已登录",
                        comparator="eq",
                    ),
                    2,
                ),
                ("mark_functional_step", dict(source_step_no=2), None),
                (
                    "assert_element_visible",
                    dict(
                        source_step_no=2,
                        step_name="检查开关",
                        quote="深度信息关闭。",
                        state_check="unchecked",
                    ),
                    -1,
                ),
                (
                    "exclude_expectation",
                    dict(source_step_no=2, quote="布局", reason="布局不可断言"),
                    None,
                ),
                (
                    "exclude_expectation",
                    dict(source_step_no=2, quote="顺序", reason="布局不可断言"),
                    None,
                ),
                ("done", dict(text="完成", success=True), None),
            ]
        )
        prompts = []

        async def invoke(model, messages, output_format, **kwargs):
            prompts.append(str([m.model_dump() for m in messages]))
            if len(prompts) == 1:
                raise RuntimeError("400 unsupported image API-KEY-MARKER")
            name, args, index = next(actions)
            if index is not None:
                selectors = self.rec.browser.session._cached_selector_map
                ids = [
                    k for k, n in selectors.items() if n.node_name.lower() in ("input", "button")
                ]
                args["index"] = ids[index]
            return ChatInvokeCompletion(completion=output_format(action=[{name: args}]), usage=None)

        with patch.object(ChatOpenAI, "ainvoke", invoke):
            self.assertFalse(await self.rec.run())
        self.assertIn("image_url", prompts[0])
        self.assertNotIn("image_url", prompts[1])
        self.assertEqual(self.row["coverage"], "partial")
        self.assertEqual(self.row["limitations"], ["布局不可断言"])
        steps = yaml.safe_load(_yaml([self.row]))[0]["stepsJson"]
        self.assertEqual(
            [s["keyword"] for s in steps],
            ["open", "input", "input", "click", "assert_text", "assert_visible"],
        )
        self.assertEqual(
            [s["operationValue"] for s in steps[:3]], ["{{baseUrl}}", "{{password}}", "{{tenant}}"]
        )
        self.assertIn("深度信息", steps[-1]["locatorValue"])
        self.assertEqual(
            [m["mappedStepOrders"] for m in self.row["stepMapping"]], [[1, 2, 3, 4, 5], [6]]
        )
        self.assertEqual(self.recording.client.post.call_count, 2)
        self.assertTrue(self.recording.preview.emit_frame.called)
        self.assertTrue(self.recording.preview.emit_step.called)
        for secret in ["API-KEY-MARKER", "Secret42!"]:
            self.assertNotIn(
                secret, str(prompts) + str(self.row) + str(self.recording.preview.mock_calls)
            )

    async def test_mismatch_records_expected_switch_state_and_continues_to_next_step(self):
        from browser_use.llm.views import ChatInvokeCompletion

        self.case["content"]["steps"] = [
            dict(action="检查开关", expected="深度信息开启"),
            dict(action="点击开关", expected="深度信息开启"),
        ]
        self.row = _row(self.case)
        self.rec = BrowserUseRecorder(self.recording, self.case, self.row)
        turns = iter(["assert", "mark", "click", "assert", "done"])

        async def invoke(agent, messages, output_format, **kwargs):
            turn = next(turns)
            if turn == "done":
                action = {"done": dict(text="已录制，初始状态不符", success=False)}
            elif turn == "mark":
                action = {"mark_functional_step": dict(source_step_no=2)}
            else:
                ids = [
                    k
                    for k, n in self.rec.browser.session._cached_selector_map.items()
                    if n.attributes.get("role") == "switch"
                ]
                if turn == "click":
                    action = {"click": dict(index=ids[-1])}
                else:
                    action = {
                        "assert_element_visible": dict(
                            source_step_no=self.rec.current,
                            index=ids[-1],
                            step_name="验证深度信息开启",
                            quote="深度信息开启",
                            state_check="checked",
                        )
                    }
            return ChatInvokeCompletion(completion=output_format(action=[action]), usage=None)

        with patch("browser_use.ChatOpenAI.ainvoke", invoke):
            self.assertFalse(await self.rec.run())
        self.assertEqual(self.rec.mismatched_orders, {2})
        self.assertEqual(self.row["coverage"], "full")
        self.assertEqual([m["mappedStepOrders"] for m in self.row["stepMapping"]], [[1, 2], [3, 4]])
        steps = self.row["stepsJson"]
        self.assertIn("@aria-checked='true'", steps[1]["locatorValue"])
        self.assertEqual(steps[2]["keyword"], "click")
        self.assertEqual(steps[3]["locatorValue"], steps[1]["locatorValue"])
        previews = [
            call.args[0]
            for call in self.recording.preview.emit_step.call_args_list
            if call.args[0]["stepOrder"] == 2
        ]
        self.assertEqual([step["status"] for step in previews], ["running", "passed"])
        self.assertIsNone(previews[-1]["errorMessage"])


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {}))
        os.environ.pop("MTX_BROWSER_USE_VISION", None)

    def test_chromium_path_prefers_configuration_then_playwright_then_local_cache(self):
        cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        default = cache / "chromium-1234/chrome-linux64/chrome"
        browser = Mock(executable_path=str(default))
        with self.assertRaises(BrowserUnavailable):
            chromium_path(browser)
        for folder in ("chrome-linux", "chrome-linux64"):
            fallback = cache / "chromium-1111" / folder / "chrome"
            fallback.parent.mkdir(parents=True)
            fallback.touch()
            self.assertEqual(chromium_path(browser), str(fallback))
        default.parent.mkdir(parents=True)
        default.touch()
        self.assertEqual(chromium_path(browser), str(default))
        self.assertEqual(chromium_path(browser, "/opt/browser"), "/opt/browser")

    def test_options(self):
        settings = UiGenerationConfig()
        self.assertTrue(settings.vision_enabled())
        self.assertFalse(UiGenerationConfig(browser_use_vision=False).vision_enabled())
        self.assertEqual(settings.browser_use_max_steps, 60)
        for n in [4, 121]:
            with self.assertRaises(ValueError):
                UiGenerationConfig(browser_use_max_steps=n)
        for raw in ("1", "true", "0", "false"):
            os.environ["MTX_BROWSER_USE_VISION"] = raw
            self.assertEqual(settings.vision_enabled(), raw in {"true", "1"})

    def test_provider_and_tool_allowlist(self):
        from browser_use import ChatAnthropic, ChatOpenAI
        from browser_use.llm import ChatDeepSeek

        recording, case = fixture(self)
        recorder = BrowserUseRecorder(recording, case, _row(case))
        for api, model_name, cls in [
            ("openai-completions", "gpt-test", ChatOpenAI),
            ("openai-completions", "deepseek-chat", ChatDeepSeek),
            ("openai-responses", "gpt-test", ChatOpenAI),
            ("anthropic-messages", "claude-sonnet", ChatAnthropic),
        ]:
            recording.task.payload.llm_credentials.model = model_name
            recording.agent_config = PiConfig(api=api)
            model = recorder._llm()
            self.assertIsInstance(model, cls)
            self.assertEqual(model.base_url, recording.task.payload.llm_credentials.base_url)
        tools = recorder.tools()
        original = tools.registry.registry.actions["click"]
        tools.set_coordinate_clicking(True)
        self.assertIs(tools.registry.registry.actions["click"], original)
        self.assertFalse(
            set(tools.registry.registry.actions)
            & {"evaluate", "upload_file", "search", "read_file", "write_file", "go_back"}
        )

    def test_guards(self):
        for mode in ("allow_write", "read_only"):
            browser = GuardedPage("https://example.org", mode, None)
            with self.assertRaises(Blocked) as err:
                browser.guard_action("全 部 删 除")
            self.assertEqual(err.exception.category, "high_risk_action")
            browser.guard_action("登 录")
            self.assertTrue(browser.login)
            if mode == "read_only":
                with self.assertRaises(Blocked) as err:
                    browser.guard_action("保存")
                self.assertEqual(err.exception.category, "write_mode_required")
            else:
                browser.guard_action("保存")

    def test_config_and_environment_route_through_independent_replay(self):
        from testing_agent_ai_worker.tasks.ui_case_generate import browser_use_recorder

        timeout = dict(status="failed", failedStepOrder=4, errorMessage="Timeout 8000ms exceeded")
        for env, matches, replay in [
            (False, True, dict(status="success")),
            (False, False, timeout),
            (
                False,
                True,
                dict(
                    status="failed",
                    stepResults=[
                        dict(
                            stepOrder=4,
                            keyword="assert_visible",
                            success=False,
                            errorMessage="Locator.wait_for: Timeout 8000ms exceeded",
                        )
                    ],
                ),
            ),
            (True, False, dict(status="success")),
        ]:
            with self.subTest(env=env, matches=matches, replay=replay):
                settings = UiGenerationConfig()
                os.environ["MTX_BROWSER_USE_VISION"] = "0" if env else "1"
                rec, case = fixture(self, settings=settings)
                rec.meta["uiSurfaceBrowserUrl"] = "/browser"
                case["content"]["steps"] = [
                    dict(action="登录", expected="开关开启"),
                    dict(action="检查", expected="已登录。布局"),
                ]

                def post(path, body):
                    if path == "/resolve":
                        return {"values": {"password": "Secret42!"}, "secretNames": ["password"]}
                    return {"runId": "run"}

                rec.client.post.side_effect = post
                rec.client.get.side_effect = [
                    {"loginNote": "输入{{password}}"},
                    dict(runId="run", durationMs=10, **replay),
                ]
                agent = Mock()
                agent.history.is_done.return_value = False
                agent.state.consecutive_failures = 0
                agent.close = AsyncMock()
                agent.eventbus.stop = AsyncMock()
                agent.agent_directory = rec.workspace / "agent"
                element = AsyncMock()
                element.evaluate_handle.return_value.as_element = Mock(return_value=None)
                element.get_attribute.return_value = "password"
                element.is_visible.return_value = True
                element.evaluate.return_value = "登录"
                element.text_content.return_value = "已登录"
                element.bounding_box.return_value = None

                @asynccontextmanager
                async def start(browser, settings):
                    browser.session = AsyncMock()
                    browser.page = Mock(url=rec.env["baseUrl"], goto=AsyncMock())
                    yield

                @asynccontextmanager
                async def by_index(index):
                    yield element, {}

                actions = [
                    ("input", dict(index=1, text="{{password}}")),
                    ("click", dict(index=2)),
                    (
                        "assert_element_visible",
                        dict(
                            source_step_no=1,
                            index=3,
                            quote="开关开启",
                            step_name="开关",
                            state_check="checked",
                        ),
                    ),
                    (
                        "assert_element_text",
                        dict(
                            source_step_no=2,
                            index=4,
                            quote="已登录。",
                            expected_text="已登录",
                            comparator="eq",
                            step_name="状态",
                        ),
                    ),
                    (
                        "exclude_expectation",
                        dict(source_step_no=2, quote="布局", reason="不可断言"),
                    ),
                ]

                async def step(info):
                    name, params = actions[info.step_number]
                    tools = constructor.call_args.kwargs["tools"]
                    await tools.registry.execute_action(name, params)
                    agent.history.is_successful.return_value = info.step_number == len(actions) - 1

                async def synth(page, element, state):
                    return dict(
                        locatorType="css",
                        locatorValue='[aria-checked="true"]' if state else "#item",
                        actual_matches=matches if state else True,
                    )

                agent.step = step
                with (
                    patch.object(GuardedPage, "start", start),
                    patch.object(GuardedPage, "element", side_effect=by_index),
                    patch.object(browser_use_recorder, "synthesize_locator", synth),
                    patch("browser_use.Agent", return_value=agent) as constructor,
                    patch.object(asyncio, "sleep", new_callable=AsyncMock),
                ):
                    result = recorded_executor.execute_recorded(
                        task=rec.task,
                        started_at=datetime.now().astimezone(),
                        progress_callback=Mock(),
                        source_root=None,
                        workspace=rec.workspace,
                        config_path="",
                        settings=settings,
                        prompt_runner=rec.runner,
                        client=rec.client,
                        agent_config=rec.agent_config,
                    )
                self.assertEqual(constructor.call_args.kwargs["use_vision"], not env)
                artifact = json.loads(result.intermediate_json_text)["uiRecordedCases"]
                self.assertEqual(artifact["schemaVersion"], "ui_recorded_cases/1.0")
                row = artifact["cases"][0]
                expected = "partial" if replay["status"] == "success" else "suspected_defect"
                self.assertEqual(row["status"], expected, row)
                self.assertEqual(row["coverage"], "partial")
                self.assertEqual(row["repairRounds"], 0)
                self.assertEqual(row["stepMapping"][0]["mappedStepOrders"], [1, 2, 3, 4])
                self.assertEqual(row["stepMapping"][1]["mappedStepOrders"], [5])
                self.assertEqual(row["stepsJson"][3]["locatorValue"], '[aria-checked="true"]')
                self.assertEqual(json.loads(result.result_summary_json)["caseCount"], 1)
                self.assertEqual(row["stepsJson"][1]["operationValue"], "{{password}}")
                self.assertEqual(
                    row["stepsJson"], yaml.safe_load(result.output_yaml)[0]["stepsJson"]
                )
                self.assertEqual(rec.client.post.call_args.args[0], "/replay")
                self.assertEqual(rec.client.post.call_args.args[1]["stepsJson"], row["stepsJson"])
                element.fill.assert_awaited_once_with("Secret42!")
                self.assertEqual(
                    constructor.call_args.kwargs["sensitive_data"]["password"], "Secret42!"
                )
                self.assertNotIn(
                    "Secret42!",
                    constructor.call_args.kwargs["task"]
                    + str(artifact)
                    + str(rec.client.post.call_args),
                )
                rec.runner.assert_not_called()


class IndexedElementTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        recording, case = fixture(self)
        self.rec = BrowserUseRecorder(recording, case, _row(case))
        self.browser = self.rec.browser
        self.browser.page = Mock(url=self.rec.base, evaluate_handle=AsyncMock())
        self.browser.cdp = AsyncMock()
        self.browser.session = Mock(
            agent_focus_target_id="tab",
            get_dom_element_by_index=AsyncMock(
                return_value=Mock(target_id="tab", backend_node_id=42, ax_node=None)
            ),
        )

    async def test_stale_node_after_reload_is_recoverable(self):
        self.browser.cdp.send.side_effect = Error("No node with given id found")
        with self.assertRaises(Blocked) as stale:
            async with self.browser.element(1):
                self.fail("stale element was yielded")
        self.assertEqual(stale.exception.category, "locator_ambiguous")
        self.assertEqual(stale.exception.reason, "元素索引已失效")
        self.browser.cdp.send.assert_awaited_once_with("DOM.resolveNode", {"backendNodeId": 42})

        result = await self.rec.tools().registry.execute_action("click", dict(index=1))
        self.assertIn("索引 1 已失效或无法唯一定位", result.error)
        self.assertFalse(result.is_done)
        self.assertIsNone(self.browser.blocked)
        self.assertEqual(self.rec.row["stepsJson"], [])

    async def test_failed_transfer_releases_object_even_if_context_is_gone(self):
        self.browser.cdp.send.side_effect = [
            {"object": {"objectId": "old"}},
            Error("Execution context was destroyed"),
            Error("Cannot find context"),
        ]
        with self.assertRaises(Blocked) as stale:
            async with self.browser.element(1):
                self.fail("stale element was yielded")
        self.assertEqual(stale.exception.category, "locator_ambiguous")
        self.browser.cdp.send.assert_awaited_with("Runtime.releaseObject", {"objectId": "old"})

    async def test_action_error_is_not_a_lookup_failure(self):
        self.browser.cdp.send.return_value = {"object": {"objectId": "current"}}
        handle = Mock(dispose=AsyncMock())
        self.browser.page.evaluate_handle.return_value = handle
        with self.assertRaisesRegex(Error, "click failed"):
            async with self.browser.element(1):
                raise Error("click failed")
        handle.dispose.assert_awaited_once()


class ActionTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        from testing_agent_ai_worker.tasks.ui_case_generate import browser_use_recorder

        self.recording, self.case = fixture(self)
        self.case["content"]["steps"] = [dict(action="检查", expected="网址。名称。")]
        self.row = _row(self.case)
        self.rec = BrowserUseRecorder(self.recording, self.case, self.row)
        self.rec.browser.page = Mock(url=self.rec.base, goto=AsyncMock())
        self.element = AsyncMock()
        self.element.evaluate_handle.return_value.as_element = Mock(return_value=None)
        self.element.evaluate.return_value = "登录"
        self.element.text_content.return_value = "实际名称"

        @asynccontextmanager
        async def by_index(index):
            yield self.element, {}

        self.rec.browser.element = by_index
        self.enterContext(
            patch.object(
                browser_use_recorder,
                "synthesize_locator",
                new=AsyncMock(
                    return_value=dict(
                        locatorType="css", locatorValue="#target", actual_matches=True
                    )
                ),
            )
        )
        self.tools = self.rec.tools()
        self.action = self.tools.registry.execute_action

    async def test_press_url_and_mismatch_keep_expectations(self):
        await self.action("navigate", dict(url="{{baseUrl}}"))
        await self.action("send_keys", dict(index=1, keys="Enter"))
        self.element.press.assert_awaited_once_with("Enter")
        url = await self.action(
            "assert_page_url",
            dict(
                source_step_no=1,
                expected_url="{{baseUrl}}/expected",
                comparator="eq",
                quote="网址。",
                step_name="网址",
            ),
        )
        self.assertFalse(url.is_done)
        self.assertIn("继续录制", url.extracted_content)
        self.assertEqual(self.row["stepsJson"][-1]["operationValue"], "{{baseUrl}}/expected")
        result = await self.action(
            "assert_element_text",
            dict(
                source_step_no=1,
                index=1,
                expected_text="预期名称",
                comparator="contains",
                quote="名称。",
                step_name="名称",
            ),
        )
        self.assertFalse(result.is_done)
        self.assertIn("继续录制", result.extracted_content)
        self.assertEqual(self.rec.mismatched_orders, {3, 4})
        self.assertEqual(self.recording.mismatched_orders, {3, 4})
        self.assertEqual(self.row["stepsJson"][-1]["operationValue"], "预期名称")
        self.assertEqual(self.row["stepMapping"][0]["mappedStepOrders"], [1, 2, 3, 4])
        _yaml([self.row])

    async def test_guards_stop_click_and_submit_before_mutation(self):
        for mode, label, category in [
            (False, "保存", "write_mode_required"),
            (True, "支付", "high_risk_action"),
        ]:
            for action, args in [("click", {}), ("send_keys", dict(keys="Enter"))]:
                self.rec.browser.blocked = None
                self.rec.browser.write = mode
                self.element.evaluate.return_value = label
                result = await self.action(action, dict(index=1, **args))
                self.assertTrue(result.is_done)
                self.assertFalse(result.success)
                self.assertEqual(self.rec.browser.blocked.category, category)
        self.element.click.assert_not_awaited()
        self.element.press.assert_not_awaited()
        self.assertEqual(self.row["stepsJson"], [])

    async def test_stale_state_check_requests_a_switch_or_checkbox(self):
        stale = Blocked("locator_ambiguous", "元素索引已失效")
        with patch.object(self.rec.browser, "element", side_effect=stale):
            result = await self.action(
                "assert_element_visible",
                dict(
                    source_step_no=1,
                    index=1,
                    quote="网址。",
                    step_name="状态",
                    state_check="checked",
                ),
            )
        self.assertIn("switch/checkbox", result.error)
        self.assertIsNone(self.rec.browser.blocked)
        self.assertEqual(self.row["stepsJson"], [])

    async def test_environment_block_during_lookup_stops_click(self):
        with patch.object(self.rec.browser, "element", side_effect=Blocked("environment", "跨源")):
            result = await self.action("click", dict(index=1))
        self.assertTrue(result.is_done)
        self.assertFalse(result.success)
        self.assertEqual(self.rec.browser.blocked.category, "environment")
        self.element.click.assert_not_awaited()
        self.assertEqual(self.row["stepsJson"], [])

    async def test_locator_repair_cannot_remove_checked_condition(self):
        await self.action(
            "assert_element_visible",
            dict(
                source_step_no=1, index=1, quote="网址。", step_name="状态", state_check="checked"
            ),
        )
        self.row["replay"]["failedStepOrder"] = 1
        self.recording.ask = AsyncMock(return_value=dict(locatorType="css", locatorValue="button"))
        with self.assertRaises(Blocked):
            await self.recording.repair(self.case, self.row, self.row["stepsJson"])
        self.assertEqual(self.row["stepsJson"][0]["locatorValue"], "#target")

    async def test_verify_repaired_steps_tolerates_known_state_assertion_timeout(self):
        from playwright.async_api import TimeoutError as PlaywrightTimeoutError

        from testing_agent_ai_worker.tasks.ui_case_generate.browser_use_session import (
            verify_repaired_steps,
        )

        browser = GuardedPage("https://example.org", "read_only", None)
        fake_locator = Mock()
        fake_locator.wait_for = AsyncMock(side_effect=PlaywrightTimeoutError("Timeout 1000ms"))

        @asynccontextmanager
        async def fake_page(_self, settings):
            browser.page = Mock(url="https://example.org/detail")
            browser.page.locator = Mock(return_value=fake_locator)
            yield "/tmp"

        steps = [
            dict(
                orderNo=1,
                keyword="assert_visible",
                stepName="断言深度信息关闭",
                locatorType="xpath",
                locatorValue="//div[@role='switch'][@aria-checked='false']",
                operationValue="1000",
                enabled=True,
                continueOnFailure=False,
            )
        ]

        async def render(_keyword: str, value: str) -> str:
            return value

        with patch.object(GuardedPage, "playwright_page", fake_page):
            mismatches = await verify_repaired_steps(
                browser,
                UiGenerationConfig(),
                steps,
                render,
                known_mismatches={1},
            )
            self.assertEqual(mismatches, {1})

            with self.assertRaises(Blocked) as err:
                await verify_repaired_steps(
                    browser,
                    UiGenerationConfig(),
                    steps,
                    render,
                )
            self.assertEqual(err.exception.category, "locator_ambiguous")
