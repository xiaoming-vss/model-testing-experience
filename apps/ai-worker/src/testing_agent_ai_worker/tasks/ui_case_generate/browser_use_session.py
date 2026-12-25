"""A single guarded Chromium page shared by Playwright and Browser-Use over CDP."""

import base64
import json
import logging
import os
import re
import shutil
import time
from collections.abc import AsyncIterator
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

from testing_agent_ai_worker.config.models import UiGenerationConfig

from .recorded_browser import HIGH_RISK, LOGIN, MUTATION, Blocked
from .recorded_live_preview import RecordedLivePreview
from .surface_browser import BrowserUnavailable, origin_of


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
    """The deployed image installs the MCP package's Chromium revision."""
    path = Path(browser.executable_path)
    if configured or path.is_file():
        return configured or str(path)
    cli = Path(shutil.which("playwright-mcp") or "node_modules/.bin/playwright-mcp")
    manifest = cli.resolve().parents[2] / "playwright-core/browsers.json"
    if manifest.is_file():
        for item in json.loads(manifest.read_text())["browsers"]:
            if item["name"] == "chromium":
                return re.sub(r"chromium-\d+", "chromium-" + item["revision"], str(path))
    raise BrowserUnavailable("请安装 Chromium 或指定 browser_executable_path")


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
        resolved = await self.cdp.send("DOM.resolveNode", {"backendNodeId": node.backend_node_id})
        oid = resolved["object"]["objectId"]
        try:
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
        finally:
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
