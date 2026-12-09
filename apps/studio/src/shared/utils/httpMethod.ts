/**
 * HTTP 方法 → 语义色名，全站唯一来源。
 *
 * 取值由 docs/studio/UI-GUIDELINES.md「接口方法签」锁定：GET 绿、POST 蓝、PUT 橙、PATCH 紫、
 * DELETE 红，HEAD/OPTIONS 与其它方法为中性灰。颜色本体来自 foundation-tokens.css 的
 * `--app-http-method-*` 与 surface-tokens.css 的 `.tone-*` 色盘，这里只负责归类，不写具体色值。
 *
 * 方法签（`MethodBadge`）、API 测试的用例项与请求地址条（`.tone-*`）、接口库的纯文字方法色
 * 都从这里取 key，避免同一套接口数据在不同页面出现 GET/POST 相反的配色。
 */
const METHOD_KEYS = ['get', 'post', 'put', 'patch', 'delete'] as const

export type HttpMethodKey = (typeof METHOD_KEYS)[number] | 'other'

export type HttpMethodTone = 'green' | 'blue' | 'amber' | 'purple' | 'red' | 'slate'

const TONE_BY_METHOD: Record<HttpMethodKey, HttpMethodTone> = {
  get: 'green',
  post: 'blue',
  put: 'amber',
  patch: 'purple',
  delete: 'red',
  other: 'slate',
}

/** 归一成方法签的 key；HEAD/OPTIONS、空值与后端新方法都归到 `other`（中性灰）。 */
export function httpMethodKey(method?: string): HttpMethodKey {
  const key = (method ?? '').trim().toLowerCase()
  return (METHOD_KEYS as readonly string[]).includes(key) ? (key as HttpMethodKey) : 'other'
}

/** `.tone-*` 表面色盘里该方法对应的颜色名，页面写成 `tone-${tone}`。 */
export function httpMethodTone(method?: string): HttpMethodTone {
  return TONE_BY_METHOD[httpMethodKey(method)]
}
