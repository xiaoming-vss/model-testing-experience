"""One isolated, origin-confined MCP session per recording."""

import asyncio
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from urllib.parse import quote

import httpx

from testing_agent_ai_worker.config.models import UiGenerationConfig
from testing_agent_ai_worker.platform.http_client import PlatformHttpClient
from testing_agent_ai_worker.platform.task_reads import post_task_input

from .completion import xpath_literal
from .recorded_live_preview import RecordedLivePreview
from .surface_browser import SurfaceBrowser, origin_of
from .ui_variable_template import TOKEN_PATTERN, parse_tokens

HIGH_RISK = (
    r"批量删除|全部删除|删除全部|清空|注销|支付|付款|转账|发(?:送)?(?:短信|邮件)|全局权限|"
    r"bulk.?delete|delete.?bulk|delete.?all|clear.?all|deactivate|pay(?:ments?)?\b|send.?(?:sms|email)|global.?permissions"
)
MUTATION = (
    r"新增|创建|新建|保存|提交|确认|确定|删除|移除|修改|编辑|更新|发布|导入|上传|启用|禁用|"
    r"create|add\b|save|submit|confirm|delete|remove|edit|update|publish|upload|import|enable|disable"
)
LOGIN = r"登录|登陆|sign.?in|log.?in"


class Blocked(Exception):
    def __init__(self, category: str, reason: str):
        super().__init__(reason)
        self.category = category
        self.reason = reason


_GUARD = r"""
const ctx = page.context();
ctx.__record = {
  block:null, wrote:false, pending:0, secretMask:false, secretPageUrl:'',
  previewUrl:a.previewUrl||'', previewSecret:a.previewSecret||'',
  cdp:null, lastFrameAt:0, frameInFlight:false,
};
const writes = new Set();
const settle = (req, uncertain) => {
  if (!writes.delete(req)) return;
  ctx.__record.pending--;
  if (uncertain) ctx.__record.block='test_data';
};
ctx.on('requestfailed', req => settle(req,true));
ctx.on('response', response => settle(response.request(),response.status()>=400));
await ctx.routeWebSocket('**/*', socket => socket.close());
await ctx.route('**/*', async route => {
  const req = route.request(), url = new URL(req.url()), state = ctx.__record;
  if (url.origin !== a.origin) return route.abort();
  const safe = ['GET','HEAD','OPTIONS'].includes(req.method());
  const login = req.method()==='POST' && state.login &&
      /\/(login|sign[-_]?in|auth|session|token)\/?$/i.test(url.pathname);
  const target = decodeURI(url.pathname + url.search);
  if (new RegExp(a.high,'i').test(target)) state.block='high_risk_action';
  else if (!safe && !login && !a.write) state.block='write_mode_required';
  if (state.block) return route.abort();
  if (!safe && !login) {
    state.wrote=true;
    writes.add(req);
    state.pending++;
  }
  return route.continue();
});
if (ctx.__record.previewUrl && ctx.__record.previewSecret) {
  try {
    await page.setViewportSize({ width: 1280, height: 720 });
    const cdp = await ctx.newCDPSession(page);
    ctx.__record.cdp = cdp;
    cdp.on('Page.screencastFrame', async payload => {
      try { await cdp.send('Page.screencastFrameAck', { sessionId: payload.sessionId }); } catch {}
      const st = ctx.__record;
      const now = Date.now();
      const curUrl = page.url();
      if (st.secretPageUrl && curUrl !== st.secretPageUrl) {
        st.secretPageUrl = '';
      }
      if (st.secretMask || st.secretPageUrl || st.frameInFlight || now - st.lastFrameAt < 150) return;
      st.frameInFlight = true;
      st.lastFrameAt = now;
      const meta = payload.metadata || {};
      const vp = page.viewportSize() || { width: 1280, height: 720 };
      const dw = Math.max(1, Math.round(meta.deviceWidth || vp.width || 1280));
      const dh = Math.max(1, Math.round(meta.deviceHeight || vp.height || 720));
      fetch(st.previewUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-Preview-Secret': st.previewSecret },
        body: JSON.stringify({
          kind: 'frame',
          frame: {
            mime: 'image/jpeg',
            data: payload.data,
            width: Math.min(dw, 1280),
            height: Math.min(dh, 720),
            deviceWidth: dw,
            deviceHeight: dh,
            currentUrl: page.url(),
            ts: now / 1000,
          },
        }),
      }).catch(() => {}).finally(() => { st.frameInFlight = false; });
    });
    await cdp.send('Page.startScreencast', {
      format: 'jpeg', quality: 55, maxWidth: 1280, maxHeight: 720, everyNthFrame: 2,
    });
  } catch {}
}
await page.goto(a.url,{waitUntil:'domcontentloaded',timeout:20000});
"""

_STEP = r"""
const state=page.context().__record, s=a.step, k=s.keyword, v=s.operationValue;
const locate = ({locatorType:t,locatorValue:x}) => {
  switch(t){
    case 'css': return page.locator(x);
    case 'xpath': return page.locator('xpath='+x);
    case 'text': return page.getByText(x);
    case 'label': return page.getByLabel(x);
    case 'placeholder': return page.getByPlaceholder(x);
    case 'testid': case 'test_id': return page.getByTestId(x);
    case 'role': {
      const [role,...parts]=x.split('::');
      const r=x.startsWith('{') ? JSON.parse(x) : {role,name:parts.join('::')};
      return page.getByRole(r.role,r.name ? {name:String(r.name)} : {});
    }
  }
};
const saved={}, timeout=8000, options={timeout}, t0=Date.now();
const vp = page.viewportSize() || { width: 1280, height: 720 };
const emitStep = (status, durationMs, errorMessage, box) => {
  if (!state.previewUrl || !state.previewSecret) return;
  fetch(state.previewUrl, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Preview-Secret': state.previewSecret },
    body: JSON.stringify({
      kind: 'step',
      step: {
        phase: 'exploring',
        functionCaseId: a.caseId || '',
        repairRound: Number(a.repairRound || 0),
        stepOrder: Number(s.orderNo || 0),
        stepName: String(s.stepName || ''),
        keyword: String(k || ''),
        locatorType: s.locatorType || null,
        locatorValue: a.rawLocatorValue ? String(a.rawLocatorValue).slice(0, 512) : null,
        displayValue: a.displayValue ?? null,
        status,
        durationMs,
        errorMessage: errorMessage ? String(errorMessage).slice(0, 500) : null,
        box: box ? { x: box.x, y: box.y, width: box.width, height: box.height } : null,
        viewport: { width: vp.width, height: vp.height },
        masked: !!a.masked,
        ts: Date.now() / 1000,
      },
    }),
  }).catch(() => {});
};
let actual=null, mismatch=false, submitted=false, box=null;
try {
  if(state.block) return {block:state.block};
  if(new URL(page.url()).origin!==a.origin) return {block:'environment'};
  const l=s.locatorType ? locate(s) : null;
  if(l && k!=='assert_hidden'){
    await l.waitFor({state:'visible',timeout:k==='assert_visible'? Number(v)||timeout : timeout});
    if(await l.count()!==1 || !await l.isVisible()) {
      emitStep('failed', Date.now()-t0, '页面元素定位不唯一或不可见', null);
      return {ambiguous:true};
    }
    box = await l.boundingBox().catch(() => null);
  }
  emitStep('running', null, null, box);
  if (a.masked) {
    state.secretMask = true;
    if (l && k === 'input') {
      const inputType = await l.evaluate(el => String(el.getAttribute('type') || '').toLowerCase()).catch(() => '');
      if (inputType !== 'password') state.secretPageUrl = page.url();
    }
  }
  if(['click','dblclick','press'].includes(k)){
    const label=await l.evaluate(el=>{
      const button=el.closest('button,a,[role=button]') || el;
      const submit=el.form?.querySelector('button[type=submit],input[type=submit],button:not([type])');
      return [button.innerText,button.title,button.getAttribute('aria-label'),button.getAttribute('value'),
        button.getAttribute('href'),submit?.innerText,submit?.getAttribute('value')].filter(Boolean).join(' ');
    });
    if(new RegExp(a.high,'i').test(label.replace(/\s+/g,''))) return {block:'high_risk_action'};
    state.login=new RegExp(a.login,'i').test(label);
    submitted=new RegExp(a.mutation,'i').test(label.replace(/\s+/g,''));
    if(state.pending || (submitted && k==='dblclick')) return {block:'test_data'};
    if(submitted && !a.write) return {block:'write_mode_required'};
  }
  switch(k){
    case 'open': await page.goto(v,{timeout,waitUntil:'domcontentloaded'}); break;
    case 'reload': await page.reload(options); break;
    case 'click': await l.click(options); break;
    case 'dblclick': await l.dblclick(options); break;
    case 'input': case 'clear': await l.fill(k==='clear'?'':v,options); break;
    case 'press': await l.press(v,options); break;
    case 'assert_hidden': await l.waitFor({state:'hidden',timeout:Number(v)||timeout}); break;
    case 'assert_visible': break;
    case 'assert_text': case 'assert_url':
      actual=l ? (await l.textContent(options)||'').trim() : page.url();
      mismatch=s.comparator==='eq' ? actual!==v : !actual.includes(v);
      break;
    case 'wait_text': {
      const end=Date.now()+timeout;
      while(!(await l.textContent(options)||'').includes(v)){
        if(Date.now()>=end) return {timing:true};
        await page.waitForTimeout(200);
      }
      break;
    }
    case 'sleep': await page.waitForTimeout(Number(v)); break;
    case 'screenshot': await page.screenshot({fullPage:true,timeout}); break;
    default: return {block:'environment'};
  }
  for(const r of s.saveTo||[]){
    let value=page.url();
    if(r.source!=='url'){
      const target=r.locatorType ? locate(r) : l;
      try {
        await target.waitFor({state:'attached',timeout});
        if(await target.count()!==1) return {ambiguous:true};
        if(r.source==='text'){
          value=await target.textContent(options)||'';
          if(r.trim!==false) value=value.trim();
        } else if(r.source==='value') value=await target.inputValue(options);
        else value=await target.getAttribute(r.attribute,options);
      } catch(e){
        if(r.defaultValue===undefined || e.name!=='TimeoutError') throw e;
        value=r.defaultValue;
      }
    }
    saved[r.name]=value||r.defaultValue||'';
  }
  emitStep(mismatch ? 'failed' : 'passed', Date.now()-t0, mismatch ? '断言预期不匹配' : null, box);
  return {block:state.block,saved,mismatch,wrote:state.wrote};
} catch(e){
  emitStep('failed', Date.now()-t0, e && e.message ? e.message : '步骤执行失败', box);
  if(state.block) return {block:state.block};
  if(submitted || state.wrote) return {block:'test_data'};
  return s.locatorType ? {ambiguous:true} : {block:'environment'};
} finally {state.login=false; state.secretMask=false;}
"""


class RecordedBrowser(SurfaceBrowser):
    @classmethod
    @asynccontextmanager
    async def start(
        cls,
        credentials: dict,
        config: UiGenerationConfig,
        preview: RecordedLivePreview | None = None,
    ) -> AsyncIterator["RecordedBrowser"]:
        # MCP's nested task groups wrap exceptions escaping the context in ExceptionGroup.
        blocked = None
        enriched = dict(credentials)
        if preview is not None and preview.loopback_url:
            enriched["previewUrl"] = preview.loopback_url
            enriched["previewSecret"] = preview.secret
        async with super().start(enriched, config) as browser:
            try:
                yield browser
            except Blocked as exc:
                blocked = exc
            finally:
                try:
                    await browser._code(
                        "if (page.context().__record?.cdp) { await page.context().__record.cdp.send('Page.stopScreencast').catch(() => {}); }",
                        {},
                    )
                except Exception:
                    pass
        if blocked:
            raise blocked

    async def _start(self) -> None:
        self.write = self.credentials.get("writeMode") == "allow_write"
        self.values = {"baseUrl": self.credentials["url"]}
        self.secret_names: set[str] = set()
        self.wrote = False
        await self._code(
            _GUARD,
            dict(
                origin=self.origin,
                url=self.credentials["url"],
                write=self.write,
                high=HIGH_RISK,
                previewUrl=self.credentials.get("previewUrl", ""),
                previewSecret=self.credentials.get("previewSecret", ""),
            ),
        )

    async def observe(self) -> str:
        state = self._json_result(await self._code("return page.context().__record;", {}))
        if state.get("block"):
            raise Blocked(state["block"], "浏览器已拦截风险请求")
        self.wrote |= bool(state.get("wrote"))
        await self._require_origin()
        raw = await self._call("browser_snapshot")
        snapshot = raw.split("### Events", 1)[0].split("### Ran Playwright code", 1)[0]
        snapshot = re.sub(r"(Page URL: [^?#\n]+)[?#][^\n]*", r"\1", snapshot)
        snapshot = re.sub(
            r"""(textbox.*?\[ref=[^\]]+\]:)[ \t]*(?!(?:""|'')?[ \t]*$)\S.*""",
            r"\1 <filled>",
            snapshot,
            flags=re.MULTILINE,
        )
        return self.redact(snapshot)[:16000]

    async def finish(self) -> None:
        await self.observe()
        state = self._json_result(await self._code("return page.context().__record;", {}))
        if state.get("block") or state.get("pending"):
            raise Blocked(state.get("block") or "test_data", "提交结果不明，请先查证")

    async def route(self) -> str:
        return await self._evaluate("return location.pathname + location.hash;", {})

    async def perform(
        self,
        step: dict,
        client: PlatformHttpClient,
        resolve_url: str,
        *,
        case_id: str = "",
        repair_round: int = 0,
    ) -> dict:
        rendered = step.copy()
        referenced_names: set[str] = set()
        for field in ("operationValue", "locatorValue"):
            raw = step.get(field)
            if not isinstance(raw, str):
                continue
            names = {t.name for t in parse_tokens(raw)}
            referenced_names.update(names)
            missing = sorted(names - self.values.keys())
            if missing:
                if not resolve_url:
                    raise Blocked("test_data", "缺少环境变量解析接口")
                try:
                    result = await asyncio.to_thread(
                        post_task_input, client, resolve_url, {"names": missing}
                    )
                except (httpx.HTTPError, ValueError):
                    raise Blocked("environment", "环境变量解析失败") from None
                values = (result or {}).get("values") or {}
                if any(name not in values for name in missing):
                    raise Blocked("test_data", "缺少所需环境变量")
                for name in missing:
                    value = str(values[name])
                    self.values[name] = value
                    if name in result.get("secretNames", []):
                        self.secret_names.add(name)
                        self.secret_values.update((value, quote(value, safe="")))

            def replace(match: re.Match) -> str:
                name = match[1].split("|")[0].strip()
                if name not in self.values:
                    raise Blocked("test_data", "不支持的变量表达式")
                value = self.values[name]
                if field == "operationValue" and step["keyword"] == "open" and name != "baseUrl":
                    return quote(value, safe="")
                if field == "locatorValue":
                    if step["locatorType"] == "xpath":
                        return xpath_literal(value)
                    if step["locatorType"] == "css":
                        return "".join(f"\\{ord(c):x} " for c in value)
                return value

            rendered[field] = TOKEN_PATTERN.sub(replace, raw)
        if step["keyword"] == "open" and origin_of(rendered["operationValue"]) != self.origin:
            raise Blocked("environment", "禁止跨源访问")
        if (
            step["keyword"] in {"sleep", "assert_visible", "assert_hidden"}
            and not (0 if step["keyword"] == "sleep" else 1)
            <= int(rendered["operationValue"])
            <= 30000
        ):
            raise Blocked("environment", "等待时间超出录制范围")
        op_str = str(rendered.get("operationValue") or "")
        loc_str = str(rendered.get("locatorValue") or "")
        is_secret = bool(referenced_names & self.secret_names) or any(
            secret and (secret in op_str or secret in loc_str) for secret in self.secret_values
        )
        display_value: str | None = None
        if is_secret:
            display_value = "••••"
        elif step["keyword"] in {
            "input",
            "open",
            "assert_text",
            "assert_url",
            "wait_text",
            "press",
        }:
            display_value = op_str[:120]
        raw_locator = step.get("locatorValue")
        result = self._json_result(
            await self._code(
                _STEP,
                dict(
                    step=rendered,
                    origin=self.origin,
                    write=self.write,
                    high=HIGH_RISK,
                    mutation=MUTATION,
                    login=LOGIN,
                    caseId=case_id,
                    repairRound=repair_round,
                    rawLocatorValue=raw_locator if isinstance(raw_locator, str) else None,
                    masked=is_secret,
                    displayValue=display_value,
                ),
            )
        )
        if category := result.get("block"):
            raise Blocked(category, "操作被拦截或提交结果不明，请先核实实际状态")
        self.wrote |= bool(result.get("wrote"))
        self.values.update(result.pop("saved", {}))
        return result
