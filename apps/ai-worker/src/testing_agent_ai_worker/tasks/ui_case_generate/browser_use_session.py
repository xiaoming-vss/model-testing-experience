"""A single guarded Chromium page shared by Playwright and Browser-Use over CDP."""

import asyncio
import base64
import logging
import os
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from playwright.async_api import (
    BrowserType,
    ElementHandle,
    Error,
    Page,
    Request,
    Route,
    async_playwright,
)
from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
)

from testing_agent_ai_worker.config.models import UiGenerationConfig

from .dom_locator_synthesizer import replay_locator
from .recorded_guards import HIGH_RISK, LOGIN, MUTATION, Blocked, BrowserUnavailable, origin_of
from .recorded_live_preview import RecordedLivePreview
from .ui_variable_template import parse_tokens


def _configure_sdk() -> None:
    # Browser-Use sets up process-wide logging and telemetry on first import.
    os.environ.update(
        BROWSER_USE_SETUP_LOGGING="false",
        ANONYMIZED_TELEMETRY="false",
        BROWSER_USE_CLOUD_SYNC="false",
        BROWSER_USE_VERSION_CHECK="false",
    )
    for name in ("browser_use", "bubus", "cdp_use"):
        logger = logging.getLogger(name)
        logger.propagate = False
        logger.addHandler(logging.NullHandler())


_configure_sdk()


def chromium_path(browser: BrowserType, configured: str = "") -> str:
    if configured:
        return configured
    path = Path(browser.executable_path)
    if path.is_file():
        return str(path)
    if len(path.parents) >= 3:
        cache = path.parents[2]
        for revision in sorted(cache.glob("chromium-*"), reverse=True):
            for folder in ("chrome-linux64", "chrome-linux"):
                candidate = revision / folder / "chrome"
                if candidate.is_file():
                    return str(candidate)
    raise BrowserUnavailable("请安装 Chromium 或指定 browser_executable_path")


_ACTION_LABEL = """el => {
  const button=el.closest('button,a,[role=button]') || el;
  const submit=el.form?.querySelector('button[type=submit],input[type=submit],button:not([type])');
  return [button.innerText,button.title,button.getAttribute('aria-label'),button.getAttribute('value'),
      button.getAttribute('href'),submit?.innerText,submit?.getAttribute('value')].filter(Boolean).join(' ');
}"""


class GuardedPage:
    def __init__(self, base_url: str, mode: str, preview: RecordedLivePreview | None):
        self.origin = origin_of(base_url)
        self.write = mode == "allow_write"
        self.preview = preview
        self.login = False
        self.vision = True
        self.wrote = False
        self.pending: set[Request] = set()
        self.blocked: Blocked | None = None
        self.sensitive: dict[str, str] = {}

    def check(self, *, finish: bool = False) -> None:
        if self.blocked:
            raise self.blocked
        if self.page.url != "about:blank" and origin_of(self.page.url) != self.origin:
            raise Blocked("environment", "禁止跨源访问")
        if finish and self.pending:
            raise Blocked("test_data", "提交结果不明，请先查证")

    def guard_action(self, label: str) -> None:
        compact = re.sub(r"\s+", "", label)
        if re.search(HIGH_RISK, compact, re.I) or re.search(HIGH_RISK, label, re.I):
            raise Blocked("high_risk_action", "已拦截高危操作")
        if self.pending:
            raise Blocked("test_data", "提交结果不明，请先查证")
        if not self.write and re.search(MUTATION, compact, re.I):
            raise Blocked("write_mode_required", "只读模式禁止写入")
        self.login = bool(re.search(LOGIN, compact, re.I))

    async def perform_on_element(self, element: ElementHandle, step: dict, value: str) -> bool:
        """Use the same checked node for risk assessment and execution. Return any mismatch."""
        keyword = step["keyword"]
        if keyword in {"click", "press"}:
            self.guard_action(await element.evaluate(_ACTION_LABEL))
            if keyword == "click":
                await element.click()
            else:
                await element.press(value)
        elif keyword == "input":
            if await element.get_attribute("type") == "password" and not parse_tokens(
                step["operationValue"]
            ):
                raise Blocked("auth", "密码必须使用环境变量")
            await element.fill(value)
        elif keyword == "assert_visible":
            return not await element.is_visible()
        elif keyword == "assert_text":
            actual = (await element.text_content() or "").strip()
            return actual != value if step["comparator"] == "eq" else value not in actual
        else:
            raise Blocked("repair_exhausted", "不支持的录制操作")
        return False

    async def perform_on_page(self, step: dict, value: str) -> bool:
        if step["keyword"] == "open":
            if origin_of(value) != self.origin:
                raise Blocked("environment", "禁止跨源访问")
            await self.page.goto(value, wait_until="domcontentloaded", timeout=20000)
        elif step["keyword"] == "assert_url":
            actual = self.page.url
            return actual != value if step["comparator"] == "eq" else value not in actual
        elif step["keyword"] == "sleep" and 0 < int(value) <= 30000:
            await asyncio.sleep(int(value) / 1000)
        else:
            raise Blocked("repair_exhausted", "不支持的录制操作")
        return False

    def _settle(self, request: Request, failed: bool) -> None:
        if request in self.pending:
            self.pending.remove(request)
            if failed:
                self.blocked = Blocked("test_data", "提交结果不明，请先查证")

    async def _check_redirect(self, event: dict) -> None:
        # Playwright route handlers see only the first URL of a redirect chain.
        # Check each subsequent request before Chromium sends it, including 307/308.
        params = {"requestId": event["requestId"]}
        if event.get("redirectedRequestId"):
            request = event["request"]
            try:
                target = urlsplit(request["url"])
                if origin_of(request["url"]) != self.origin:
                    self.blocked = Blocked("environment", "禁止跨源重定向")
                elif re.search(HIGH_RISK, unquote(target.path + "?" + target.query), re.I):
                    self.blocked = Blocked("high_risk_action", "已拦截高危重定向")
                elif request["method"] not in {"GET", "HEAD", "OPTIONS"} and not self.write:
                    self.blocked = Blocked("write_mode_required", "只读模式禁止重定向写入")
            except BrowserUnavailable:
                self.blocked = Blocked("environment", "禁止无效重定向")
        with suppress(Error):
            if self.blocked:
                await self.cdp.send(
                    "Fetch.failRequest", dict(params, errorReason="BlockedByClient")
                )
            else:
                await self.cdp.send("Fetch.continueRequest", params)

    async def _route(self, route: Route) -> None:
        request = route.request
        try:
            if origin_of(request.url) != self.origin:
                await route.abort()
                return
            url = urlsplit(request.url)
            target = unquote(url.path + "?" + url.query)
            login = (
                self.login
                and request.method == "POST"
                and re.search(r"/(login|sign[-_]?in|auth|session|token)/?$", url.path, re.I)
            )
            if re.search(HIGH_RISK, target, re.I):
                self.blocked = Blocked("high_risk_action", "已拦截高危请求")
            elif request.method not in {"GET", "HEAD", "OPTIONS"} and not login:
                if not self.write:
                    self.blocked = Blocked("write_mode_required", "只读模式禁止写入")
                else:
                    self.wrote = True
                    self.pending.add(request)
            if self.blocked:
                await route.abort()
            else:
                await route.continue_()
        except (BrowserUnavailable, Error):
            self._settle(request, True)
            with suppress(Error):
                await route.abort()

    @asynccontextmanager
    async def start(self, settings: UiGenerationConfig) -> AsyncIterator[None]:
        from browser_use import BrowserSession

        guard = self

        class Session(BrowserSession):
            async def get_browser_state_summary(self, **kwargs):
                guard.check()
                kwargs["include_screenshot"] = guard.vision and await guard.safe_frame()
                summary = await super().get_browser_state_summary(**kwargs)
                guard.check()
                if origin_of(summary.url) != guard.origin:
                    guard.blocked = Blocked("environment", "禁止跨源访问")
                    raise guard.blocked
                if not kwargs["include_screenshot"] or not await guard.safe_frame():
                    summary.screenshot = None
                return summary

        async with self.playwright_page(settings) as tmp:
            port, path = (Path(tmp) / "DevToolsActivePort").read_text().splitlines()
            self.session = Session(
                cdp_url=f"ws://127.0.0.1:{port}{path}",
                allowed_domains=[self.origin + "/"],
                enable_default_extensions=False,
                captcha_solver=False,
                accept_downloads=False,
                downloads_path=tmp,
                headless=True,
                keep_alive=False,
            )
            yield

    @asynccontextmanager
    async def playwright_page(self, settings: UiGenerationConfig) -> AsyncIterator[str]:
        async with async_playwright() as pw:
            with TemporaryDirectory(prefix="mtx-browser-use-") as tmp:
                context = await pw.chromium.launch_persistent_context(
                    tmp,
                    headless=True,
                    executable_path=chromium_path(pw.chromium, settings.browser_executable_path),
                    args=["--remote-debugging-port=0"],
                    ignore_https_errors=settings.browser_ignore_https_errors,
                    viewport={"width": 1280, "height": 720},
                    service_workers="block",
                    accept_downloads=False,
                    env={
                        key: os.environ[key]
                        for key in ("PATH", "HOME", "TMPDIR", "LANG", "SYSTEMROOT")
                        if key in os.environ
                    },
                )
                try:
                    context.set_default_timeout(8000)
                    await context.route_web_socket("**/*", lambda socket: socket.close())
                    await context.route("**/*", self._route)
                    context.on("requestfailed", lambda req: self._settle(req, True))
                    context.on("response", lambda res: self._settle(res.request, res.status >= 400))
                    self.page = context.pages[0]
                    context.on("page", self._popup)
                    self.cdp = await context.new_cdp_session(self.page)
                    self.cdp.on("Fetch.requestPaused", self._check_redirect)
                    await self.cdp.send("Fetch.enable", {"patterns": [{"urlPattern": "*"}]})
                    yield tmp
                finally:
                    await context.close()

    async def _popup(self, page: Page) -> None:
        self.blocked = Blocked("environment", "无法回放多窗口操作")
        await page.close()

    @asynccontextmanager
    async def element(self, index: int) -> AsyncIterator[tuple[ElementHandle, dict]]:
        """Transfer the indexed backend node by reference without editing the DOM."""
        node = await self.session.get_dom_element_by_index(index)
        if node is None or node.target_id != self.session.agent_focus_target_id:
            raise Blocked("locator_ambiguous", "元素索引已失效")
        key = uuid4().hex
        oid = None
        try:
            resolved = await self.cdp.send(
                "DOM.resolveNode", {"backendNodeId": node.backend_node_id}
            )
            oid = resolved["object"]["objectId"]
            await self.cdp.send(
                "Runtime.callFunctionOn",
                {
                    "objectId": oid,
                    "functionDeclaration": "function(k){window[k]=this}",
                    "arguments": [{"value": key}],
                },
            )
            handle = await self.page.evaluate_handle(
                "k=>{const el=window[k]; delete window[k]; return el}", key
            )
        except Error:
            raise Blocked("locator_ambiguous", "元素索引已失效") from None
        finally:
            if oid is not None:
                with suppress(Error):
                    await self.cdp.send("Runtime.releaseObject", {"objectId": oid})
        try:
            if not (element := handle.as_element()):
                raise Blocked("locator_ambiguous", "无法解析所选页面元素")
            ax = node.ax_node
            yield element, dict(role=ax.role, name=ax.name) if ax else {}
        finally:
            await handle.dispose()

    async def safe_frame(self) -> bool:
        if not self.sensitive:
            return True
        # Never pass secret values to page JavaScript. Withhold images on pages
        # containing a visible echo of credentials (password inputs render bullets).
        text = await self.page.evaluate("""() => [document.body?.innerText,
            ...Array.from(document.querySelectorAll('input:not([type="password"]),textarea'),
                el=>el.value)].join('\\n')""")
        return not any(value and value in text for value in self.sensitive.values())

    async def frame(self) -> None:
        if not self.preview or not self.preview.enabled:
            return
        with suppress(Error, TimeoutError):
            if await self.safe_frame():
                data = await self.page.screenshot(type="jpeg", quality=55, timeout=1500)
                if not await self.safe_frame():
                    return
                viewport = self.page.viewport_size
                self.preview.emit_frame(
                    dict(
                        mime="image/jpeg",
                        data=base64.b64encode(data).decode(),
                        **viewport,
                        deviceWidth=viewport["width"],
                        deviceHeight=viewport["height"],
                        currentUrl=self.page.url.split("?")[0].split("#")[0],
                        ts=time.time(),
                    )
                )


async def verify_repaired_steps(
    browser: GuardedPage,
    settings: UiGenerationConfig,
    steps: list[dict],
    render: Callable[[str, str], Awaitable[str]],
    *,
    known_mismatches: set[int] | None = None,
    state_assertion_orders: set[int] | None = None,
) -> set[int]:
    """Check all locators in isolation. Independent replay decides assertion failures."""
    mismatches = set()
    tolerated = (known_mismatches or set()) | (state_assertion_orders or set())
    try:
        async with browser.playwright_page(settings):
            for step in steps:
                browser.check()
                keyword = step["keyword"]
                value = await render(keyword, str(step.get("operationValue", "")))
                if "locatorValue" in step:
                    selector = step["locatorValue"]
                    if "{{" in selector:
                        raise Blocked("locator_ambiguous", "修复定位必须使用静态标识")
                    locator = replay_locator(browser.page, step["locatorType"], selector)
                    if keyword == "assert_visible":
                        if not 0 < int(value) <= 30000:
                            raise Blocked("repair_exhausted", "等待时间超出录制范围")
                        try:
                            await locator.wait_for(state="visible", timeout=int(value))
                            mismatch = False
                        except PlaywrightTimeoutError:
                            if step["orderNo"] not in tolerated:
                                raise
                            mismatch = True
                    else:
                        element = await locator.element_handle()
                        try:
                            mismatch = await browser.perform_on_element(element, step, value)
                        finally:
                            await element.dispose()
                else:
                    mismatch = await browser.perform_on_page(step, value)
                browser.login = False
                browser.check()
                if mismatch:
                    mismatches.add(step["orderNo"])
                await browser.frame()
            browser.check(finish=True)
            if browser.wrote:
                raise Blocked("test_data", "写入结果需先查证，禁止自动重复提交")
    except (Error, ValueError):
        if browser.blocked:
            raise browser.blocked from None
        if browser.wrote:
            raise Blocked("test_data", "提交结果不明，请先查证") from None
        raise Blocked("locator_ambiguous", "修复后仍无法唯一定位或执行步骤") from None
    return mismatches
