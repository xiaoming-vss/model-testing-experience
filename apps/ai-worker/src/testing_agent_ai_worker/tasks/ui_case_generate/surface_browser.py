"""Task-scoped Playwright MCP client. Model choices never execute arbitrary code."""

from __future__ import annotations

import json
import os
import re
import shutil
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.exceptions import McpError

from testing_agent_ai_worker.config.models import UiGenerationConfig

from .surface_models import Action, Locator

REF = re.compile(r"(?:f\d+)?e\d+")
ACTION_WORDS = re.compile(
    r"删除|移除|提交|保存|确认|确定|发布|执行|发送|支付|注销|退出|下载"
    r"|\b(delete|remove|submit|save|confirm|publish|execute|send|pay|logout|download|ok)\b",
    re.IGNORECASE,
)


class BrowserUnavailable(Exception):
    """Safe user-facing browser failure independent of server/website output."""


def origin_of(raw: str) -> str:
    try:
        url = urlsplit(raw)
        default = {"http": 80, "https": 443}.get(url.scheme)
        port = url.port
    except ValueError:
        raise BrowserUnavailable("测试环境 URL 不合法") from None
    if default is None or not url.hostname or url.username is not None or url.password is not None:
        raise BrowserUnavailable("测试环境 URL 不合法")
    host = f"[{url.hostname}]" if ":" in url.hostname else url.hostname
    suffix = f":{port}" if port is not None and port != default else ""
    return f"{url.scheme}://{host}{suffix}"


def mcp_arguments(origin: str, config: UiGenerationConfig) -> list[str]:
    arguments = [
        "--headless",
        "--isolated",
        "--no-webmcp",
        "--block-service-workers",
        "--allowed-origins",
        origin,
    ]
    if config.browser_ignore_https_errors:
        arguments.append("--ignore-https-errors")
    if config.browser_executable_path:
        arguments += ["--executable-path", config.browser_executable_path]
    else:
        arguments += ["--browser", "chromium"]
    return arguments


class SurfaceBrowser:
    def __init__(self, session: ClientSession, credentials: dict[str, str], origin: str):
        self.session = session
        self.credentials = credentials
        self.origin = origin
        self.snapshot = ""
        self.login_attempted = False
        self.secret_values: set[str] = set()

    @classmethod
    @asynccontextmanager
    async def start(cls, credentials, config):
        # The session is confined to the submitted test environment origin; no
        # pre-configured allowlist decides which environments may be opened.
        origin = origin_of(credentials["url"])
        arguments = mcp_arguments(origin, config)
        env = {key: os.environ[key] for key in ("PLAYWRIGHT_BROWSERS_PATH",) if key in os.environ}
        command = shutil.which("playwright-mcp")
        if command is None:
            local = Path("node_modules/.bin/playwright-mcp").absolute()
            command = str(local) if local.is_file() else "playwright-mcp"
        async with AsyncExitStack() as stack:
            output_dir = stack.enter_context(TemporaryDirectory(prefix="mtx-ui-browser-"))
            arguments += ["--output-dir", output_dir]
            try:
                with open(os.devnull, "w") as silent:
                    reader, writer = await stack.enter_async_context(
                        stdio_client(
                            StdioServerParameters(
                                command=command, args=arguments, env=env, cwd=output_dir
                            ),
                            errlog=silent,
                        )
                    )
                    session = await stack.enter_async_context(
                        ClientSession(reader, writer, read_timeout_seconds=timedelta(seconds=75))
                    )
                    await session.initialize()
                    instance = cls(session, credentials, origin)
                    await instance._start()
            except (
                OSError,
                ValueError,
                KeyError,
                RuntimeError,
                BrowserUnavailable,
                McpError,
                ExceptionGroup,
            ):
                raise BrowserUnavailable("Playwright MCP 无法启动或打开测试页面") from None
            yield instance

    async def _call(self, tool: str, arguments: dict | None = None) -> str:
        try:
            result = await self.session.call_tool(tool, arguments)
        except McpError:
            raise BrowserUnavailable("浏览器操作未完成") from None
        if result.isError:
            raise BrowserUnavailable("浏览器操作未完成")
        return "\n".join(item.text for item in result.content if item.type == "text")

    async def _code(self, body: str, args: dict) -> str:
        # Only reviewed, static Node-side code is passed here. All data is serialized.
        code = f"async page => {{ const a = {json.dumps(args)}; {body} }}"
        return await self._call("browser_run_code_unsafe", {"code": code})

    async def _start(self):
        await self._code(
            """
            const context = page.context();
            await context.route('**/*', async route => {
              const request = route.request();
              if (new URL(request.url()).origin !== a.origin)
                return route.abort();
              if (!['GET','HEAD','OPTIONS'].includes(request.method()) &&
                  !(page.__mtxAuth === true && request.method() === 'POST'))
                return route.abort();
              return route.continue();
            });
            await page.goto(a.url, { waitUntil: 'domcontentloaded' });
        """,
            {"origin": self.origin, "url": self.credentials["url"]},
        )

    def _redact(self, text: str) -> str:
        values = set(self.secret_values)
        note = self.credentials.get("loginNote", "")
        if note:
            values.add(note)
        for value in values:
            if value:
                text = text.replace(value, "<redacted>")
                text = text.replace(json.dumps(value, ensure_ascii=False)[1:-1], "<redacted>")
        return text

    async def _require_origin(self) -> None:
        correct = await self._evaluate(
            "return location.origin === a.origin;", {"origin": self.origin}
        )
        if not correct:
            raise BrowserUnavailable("浏览器离开了当前测试环境")

    async def observe(self) -> str:
        await self._require_origin()
        raw = await self._call("browser_snapshot")
        self.snapshot = self._redact(
            raw.split("### Events", 1)[0].split("### Ran Playwright code", 1)[0]
        )
        self.snapshot = re.sub(r"(Page URL: [^?#\n]+)[?#][^\n]*", r"\1", self.snapshot)
        self.snapshot = re.sub(r"(\[ref=(?:f\d+)?e\d+\]:).*$", r"\1", self.snapshot, flags=re.M)
        lines = self.snapshot.splitlines()
        for index, line in enumerate(lines):
            if match := re.search(r"menuitem.*\[ref=((?:f\d+)?e\d+)\]", line):
                lines[index] = self._line(match[1])
        return "\n".join(lines)[:16000]

    def _line(self, ref: str) -> str:
        if not REF.fullmatch(ref):
            raise BrowserUnavailable("请选择当前页面快照里的控件")
        lines = self.snapshot.splitlines()
        for index, line in enumerate(lines):
            if f"[ref={ref}]" in line:
                indent = len(line) - len(line.lstrip())
                for child in lines[index + 1 :]:
                    if len(child) - len(child.lstrip()) <= indent:
                        break
                    if "text:" in child:
                        line += " " + child.strip()
                return line
        raise BrowserUnavailable("控件引用已过期")

    async def apply(self, action: Action):
        await self._require_origin()
        if action.action == "login":
            await self._login(action)
        elif action.action == "navigate":
            if (
                not action.value.startswith("/")
                or action.value.startswith("//")
                or "\\" in action.value
            ):
                raise BrowserUnavailable("只能导航到当前测试环境中的路径")
            await self._call("browser_navigate", {"url": self.origin + action.value})
        elif action.action == "click":
            line = self._line(action.ref)
            if ACTION_WORDS.search(line) or not re.search(
                r"button|link|menuitem|tab|option|combobox|checkbox", line
            ):
                raise BrowserUnavailable("只允许点击已识别的导航、查看和状态入口")
            await self._call("browser_click", {"target": action.ref})
        elif action.action == "fill":
            line = self._line(action.ref)
            if not re.search(r"搜索|查询|筛选|search|filter", line, re.I):
                raise BrowserUnavailable("只能填入查询或筛选字段")
            await self._call("browser_type", {"target": action.ref, "text": action.value})

    async def _login(self, action: Action):
        if (
            self.login_attempted
            or not action.fields
            or not re.search(
                r"button.*(登\s*录|sign in|log in|login)", self._line(action.ref), re.I
            )
            or any(
                not re.search(r"textbox", self._line(field.ref), re.I) for field in action.fields
            )
        ):
            raise BrowserUnavailable("当前页面无法识别登录表单")
        self.login_attempted = True
        self.secret_values.update(field.value for field in action.fields)
        await self._code(
            "if (new URL(page.url()).origin !== a.origin) throw Error('origin'); page.__mtxAuth=true;",
            {"origin": self.origin},
        )
        try:
            for field in action.fields:
                await self._call("browser_type", {"target": field.ref, "text": field.value})
            await self._call("browser_click", {"target": action.ref})
        finally:
            await self._code("page.__mtxAuth=false;", {})

    async def _evaluate(self, body: str, arguments: dict):
        function = "() => { const a = " + json.dumps(arguments) + "; " + body + " }"
        raw = await self._call("browser_evaluate", {"function": function})
        return self._json_result(raw)

    @staticmethod
    def _json_result(raw: str):
        value = raw.split("### Result\n", 1)[-1].split("\n### ", 1)[0]
        try:
            return json.loads(value)
        except ValueError:
            raise BrowserUnavailable("浏览器未返回可解析的定位证据") from None

    async def at_state(self, route: str, marker: str) -> bool:
        parts = list(filter(None, route.split("?")[0].split("/"))) if route else []
        path = ""
        if parts:
            path = (
                "^/"
                + "/".join(
                    r"[^/]+"
                    if part.startswith(":") or (part.startswith("{") and part.endswith("}"))
                    else re.escape(part)
                    for part in parts
                )
                + "/?$"
            )
        return await self._evaluate(
            """
            const titled = [...document.querySelectorAll(
              'h1,h2,h3,h4,h5,h6,[role=heading],[role=tab][aria-selected=true],[class*="title"],[class*="header"]'
            )].filter(el => el.checkVisibility() && (el.innerText || '').includes(a.marker));
            return location.origin === a.origin
              && (!a.path || new RegExp(a.path).test(location.pathname))
              && (!a.marker || titled.length > 0);
        """,
            {"origin": self.origin, "path": path, "marker": marker},
        )

    async def has_password_input(self) -> bool:
        return await self._evaluate(
            """
            return location.origin === a.origin && [...document.querySelectorAll('input[type=password]')]
              .some(el => el.checkVisibility());
        """,
            {"origin": self.origin},
        )

    def redact(self, text: str) -> str:
        return self._redact(text)

    async def inspect(self, marker: str = "") -> dict:
        return await self._evaluate(
            """
            const dialogs = [...document.querySelectorAll('[role=dialog]')].filter(el => el.checkVisibility());
            const titled = (dialog) => [...dialog.querySelectorAll(
              'h1,h2,h3,h4,h5,h6,[role=heading],[role=tab][aria-selected=true],[class*="title"],[class*="header"]'
            )].some(el => el.checkVisibility() && (el.innerText || '').includes(a.marker));
            const dialog = a.marker ? dialogs.filter(titled).at(-1) : null;
            const root = dialog || document;
            const controls = [...root.querySelectorAll('button,input,textarea,select,a,[role],[data-testid]')]
              .filter(el => el.checkVisibility() && (dialog || !el.closest('[role=dialog]')));
            return {
              scope: dialog ? 'dialog' : 'page',
              truncated: controls.length > 80,
              controls: controls.slice(0, 80).map(el => ({
                tag: el.localName, id: el.id, name: el.getAttribute('name'),
                testId: el.getAttribute('data-testid'), role: el.getAttribute('role'),
                ariaLabel: el.getAttribute('aria-label'), inDialog:root !== document,
                label: el.getAttribute('aria-label') || [...(el.labels || [])].map(x => x.textContent.trim()).join(' '),
                placeholder: el.getAttribute('placeholder'),
                title: el.getAttribute('title'),
                type: el.getAttribute('type'),
                text: el.textContent.trim().slice(0, 160)
              }))
            };
        """,
            {"marker": marker},
        )

    async def verify_many(self, locators: list[Locator]) -> list[dict]:
        raw = await self._code(
            """
            const results = [];
            for (const item of a.items) {
              try {
                let matches;
                if (item.type === 'css') matches = page.locator('css=' + item.value);
                else if (item.type === 'xpath') matches = page.locator('xpath=' + item.value);
                else if (item.type === 'label') matches = page.getByLabel(item.value, {exact:true});
                else if (item.type === 'text') matches = page.getByText(item.value, {exact:true});
                else if (item.type === 'placeholder') matches = page.getByPlaceholder(item.value, {exact:true});
                else if (item.type === 'test_id' || item.type === 'testid') matches = page.getByTestId(item.value);
                else {
                  const value = item.value.startsWith('{') ? JSON.parse(item.value) :
                    {role:item.value.split('::')[0], name:item.value.split('::').slice(1).join('::') || undefined};
                  matches = page.getByRole(value.role, {name:value.name,exact:true});
                }
                results.push(await matches.evaluateAll(elements => {
                  const visible = elements.filter(el => el.checkVisibility());
                  const item = visible[0];
                  return {
                    matches: visible.length, tag: item?.localName || '',
                    label:item ? (item.getAttribute('aria-label') ||
                       [...(item.labels || [])].map(x => x.textContent.trim()).join(' ') ||
                       item.getAttribute('placeholder') ||
                       (['button','a'].includes(item.localName) ? item.textContent.trim() : '')).slice(0, 160) : ''
                  };
                }));
              } catch (error) {
                results.push({matches: 0, tag: '', label: ''});
              }
            }
            return results;
        """,
            {
                "items": [
                    {"type": locator.locatorType, "value": locator.locatorValue}
                    for locator in locators
                ]
            },
        )
        evidence = self._json_result(raw)
        if not isinstance(evidence, list):
            raise BrowserUnavailable("浏览器未返回可解析的定位证据")
        return [
            {**item, "label": self._redact(str(item.get("label", "")))[:160]}
            for item in evidence
            if isinstance(item, dict)
        ]
