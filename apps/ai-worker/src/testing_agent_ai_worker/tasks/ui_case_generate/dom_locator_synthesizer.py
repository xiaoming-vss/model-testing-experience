"""Derive replay selectors from a live node, never from a model's selector guess."""

import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal, TypedDict

from playwright.async_api import ElementHandle, Error, Locator, Page

from .recorded_guards import Blocked

StateCheck = Literal["checked", "unchecked"]


class VerifiedLocator(TypedDict):
    locatorType: str
    locatorValue: str
    actual_matches: bool


# State predicates must never contribute to *identity*. Verify the unqualified
# selector first, even when the requested state currently matches no element.
_CANDIDATES = r"""
(el, {state, role, name}) => {
  if (!el.isConnected || el.ownerDocument !== document) return null;
  const attr = key => el.getAttribute(key);
  const norm = s => (s || '').trim().replace(/\s+/g, ' ');
  const literal = s => !s.includes("'") ? "'"+s+"'" : !s.includes('"') ? '"'+s+'"'
    : "concat('" + s.split("'").join("',\"'\",'") + "')";
  const stable = s => s && /^[a-zA-Z_][\w-]*$/.test(s) &&
    !/^(rc-|el-id-|radix-|headlessui-|mui-|:r)|\d{4,}|[0-9a-f]{8}|(?:^|-)\d+(?:-|$)/i.test(s);
  const css = s => Array.from(document.querySelectorAll(s));
  const xpath = s => {
    const r = document.evaluate(s,document,null,XPathResult.ORDERED_NODE_SNAPSHOT_TYPE,null);
    return Array.from({length:Math.min(2,r.snapshotLength)},(_,i)=>r.snapshotItem(i));
  };
  const unique = (nodes, target=el) => nodes.length === 1 && nodes[0] === target;
  let matches = true, cs = '', xp = '';
  if (state) {
    const want = state === 'checked', aria = attr('aria-checked');
    if (aria === 'true' || aria === 'false') {
      matches = (aria === 'true') === want;
      cs = '[aria-checked="'+want+'"]';
      xp = "[@aria-checked='"+want+"']";
    } else if (el.matches('input[type=checkbox]')) {
      matches = el.checked === want;
      cs = want ? ':checked' : ':not(:checked)';
    } else {
      const token = Array.from(el.classList).find(c => /(^|-)checked$|--active$/.test(c))
        || (el.matches('.ant-switch') ? 'ant-switch-checked' :
            el.matches('.el-switch') ? 'is-checked' :
            el.matches('.n-switch') ? 'n-switch--active' : null);
      if (!token || aria !== null) return null;
      matches = el.classList.contains(token) === want;
      cs = want ? '.'+CSS.escape(token) : ':not(.'+CSS.escape(token)+')';
      const has = "contains(concat(' ',normalize-space(@class),' '),"+literal(' '+token+' ')+")";
      xp = want ? '['+has+']' : '[not('+has+')]';
    }
  }
  const candidates = [];
  const add = (kind,value) => {
    if (value && !value.includes('{{')) candidates.push([kind,value]);
  };
  function verify(kind, base) {
    if (base.includes('{{')) return false;
    const query = kind === 'css' ? css : xpath;
    if (!unique(query(base))) return false;
    const value = base + (kind === 'css' ? cs : xp);
    const nodes = query(value);
    if (matches ? !unique(nodes) : nodes.length !== 0) return false;
    add(kind,value);
    return true;
  }
  const result = {matches,candidates};
  for (const key of ['data-testid','data-test-id']) {
    const value = attr(key);
    if (!value) continue;
    if (!state) add('test_id',value);
    // Replay uses Playwright's default data-testid attribute only.
    if (verify('css','['+key+'="'+CSS.escape(value)+'"]')) return result;
  }
  const tag = el.localName, label = attr('aria-label') || norm(el.labels?.[0]?.innerText);
  if (!state) {
    add('placeholder',attr('placeholder'));
    add('label',label);
    role ||= attr('role') || ({button:'button',a:'link',textarea:'textbox',select:'combobox',
      input:({checkbox:'checkbox',radio:'radio',submit:'button',button:'button'})[el.type] || 'textbox'})[tag];
    name ||= label || norm((attr('aria-labelledby') || '').split(/\s+/)
      .map(id=>document.getElementById(id)?.textContent).join(' ')) || norm(el.innerText) || attr('title');
    if (role && name) add('role',JSON.stringify({role,name,exact:true}));
  } else {
    for (const key of ['placeholder','aria-label']) {
      if (attr(key) && verify('css','['+key+'="'+CSS.escape(attr(key))+'"]')) return result;
    }
  }
  if (stable(el.id) && verify('css','#'+CSS.escape(el.id))) return result;

  const cls = Array.from(el.classList).find(c => stable(c) &&
      !/(checked|disabled|focus|active|loading|selected|hover|open)/i.test(c));
  const predicate = attr('role') ? '[@role='+literal(attr('role'))+']' :
      attr('type') ? '[@type='+literal(attr('type'))+']' :
      cls ? "[contains(concat(' ',normalize-space(@class),' '),"+literal(' '+cls+' ')+")]" : '';
  let parent = el;
  if (!state || xp) for (let i=1; i<=5 && (parent=parent.parentElement); i++) {
    if (!parent.matches('tr,li,[class*="row"],[class*="item"],div,section,label')) continue;
    const walker = document.createTreeWalker(parent,NodeFilter.SHOW_TEXT);
    for (let n=0, node; n<80 && (node=walker.nextNode()); n++) {
      const text = norm(node.textContent);
      if (!text || text.length>48 || el.contains(node) ||
          node.parentElement.closest('script,style,button,[role=switch],[aria-hidden=true]')) continue;
      const anchor = '//text()[normalize-space(.)='+literal(text)+']';
      if (!unique(xpath(anchor),node)) continue;
      let up = node.parentElement, depth = 1;
      while (up !== parent) { up=up.parentElement; depth++; }
      const container = anchor+'/ancestor::*['+depth+']';
      if (verify('xpath',container+'//'+tag+predicate)) return result;
    }
  }
  let path = '';
  for (let node=el; node; node=node.parentElement) {
    const tail = path ? ' > '+path : '';
    if (stable(node.id) && verify('css','#'+CSS.escape(node.id)+tail)) return result;
    let part = node.localName;
    if (node === el && cls && verify('css',part+'.'+CSS.escape(cls))) return result;
    if (verify('css',part+tail)) return result;
    const peers = Array.from(node.parentElement?.children || []).filter(p=>p.localName===part);
    if (peers.length > 1) part += ':nth-of-type('+(peers.indexOf(node)+1)+')';
    path = part+tail;
    if (verify('css',path)) return result;
  }
  return result;
}
"""


def replay_locator(page: Page, kind: str, value: str) -> Locator:
    """Mirror api-ui-worker's matching semantics, including JSON role exact flags."""
    if kind == "role":
        if value.startswith("{"):
            parsed = json.loads(value)
            if not isinstance(parsed, dict):
                raise ValueError("role JSON 定位器必须是对象")
            role = parsed.get("role")
            name = parsed.get("name")
            exact = parsed.get("exact")
            if not isinstance(role, str) or not role:
                raise ValueError("role 定位器缺少 role")
            if exact is not None and not isinstance(exact, bool):
                raise ValueError("role 定位器的 exact 必须是布尔值")
            if name:
                return page.get_by_role(role, name=str(name), exact=bool(exact))
            return page.get_by_role(role)
        role, _, name = value.partition("::")
        return page.get_by_role(role, name=name or None)
    if kind == "xpath":
        return page.locator("xpath=" + value)
    return {
        "text": page.get_by_text,
        "testid": page.get_by_test_id,
        "test_id": page.get_by_test_id,
        "placeholder": page.get_by_placeholder,
        "label": page.get_by_label,
        "css": page.locator,
    }[kind](value)


@asynccontextmanager
async def resolve_interaction_target(
    element: ElementHandle,
    *,
    state_check: StateCheck | None = None,
    promote_control: bool = False,
) -> AsyncIterator[ElementHandle]:
    if not state_check and not promote_control:
        yield element
        return
    handle = await element.evaluate_handle(
        r"""(el, state) => {
          if (state) {
            const sel = '[role=switch],[role=checkbox],input[type=checkbox],'
              + '.ant-switch,.el-switch,.n-switch,[aria-checked]';
            const up = el.closest(sel);
            if (up) return up;
            const down = el.querySelectorAll(sel);
            return down.length === 1 ? down[0] : null;
          }
          if (!el.matches('svg,path,use,g,circle,rect,polygon,polyline,line,i,span') &&
              !el.closest('svg')) return null;
          const control = el.closest('button,a,[role=button],[role=menuitem],'
            + '[role=tab],[role=option],[role=link]');
          if (!control || control === el) return null;
          const interactive = 'button,a,input,select,textarea,[role],[tabindex],[onclick],[contenteditable]';
          for (let node = el; node !== control; node = node.parentElement) {
            if (node.matches(interactive) || node.onclick) return null;
          }
          if (el.matches('span,i')) {
            const norm = node => (node.innerText || '').trim().replace(/\s+/g, ' ');
            const text = norm(el);
            if (el.matches('span') && !text) return null;
            if (text && text !== norm(control)) return null;
            if (control.querySelector(interactive) ||
                getComputedStyle(el).pointerEvents !== getComputedStyle(control).pointerEvents)
              return null;
          }
          return control;
        }""",
        state_check,
    )
    try:
        yield handle.as_element() or element
    finally:
        await handle.dispose()


async def synthesize_locator(
    page: Page,
    element: ElementHandle,
    state_check: StateCheck | None = None,
    *,
    role: str | None = None,
    name: str | None = None,
    promote_control: bool = False,
) -> VerifiedLocator:
    async with resolve_interaction_target(
        element, state_check=state_check, promote_control=promote_control
    ) as target:
        if target is not element:
            # The indexed node's accessibility data does not describe its enclosing control.
            role = name = None
        data = await target.evaluate(_CANDIDATES, dict(state=state_check, role=role, name=name))
        if data:
            for kind, value in data["candidates"]:
                try:
                    locator = replay_locator(page, kind, value)
                    if await locator.evaluate_all(
                        "(nodes,el) => nodes.length===1 && nodes[0]===el"
                        if data["matches"]
                        else "nodes => nodes.length===0",
                        target,
                    ):
                        return VerifiedLocator(
                            locatorType=kind, locatorValue=value, actual_matches=data["matches"]
                        )
                except (Error, ValueError):
                    # E.g. a custom role unsupported by Playwright.
                    continue
    raise Blocked("locator_ambiguous", "无法唯一定位控件或核实所需状态")
