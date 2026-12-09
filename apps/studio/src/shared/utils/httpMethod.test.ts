import { describe, expect, it } from 'vitest'
import { httpMethodKey, httpMethodTone } from './httpMethod'

describe('HTTP 方法配色', () => {
  it('GET 绿、POST 蓝、PUT 橙、PATCH 紫、DELETE 红（UI-GUIDELINES 接口方法签）', () => {
    expect(httpMethodTone('GET')).toBe('green')
    expect(httpMethodTone('POST')).toBe('blue')
    expect(httpMethodTone('PUT')).toBe('amber')
    expect(httpMethodTone('PATCH')).toBe('purple')
    expect(httpMethodTone('DELETE')).toBe('red')
  })

  it('HEAD/OPTIONS、空值与未知方法归到中性灰，不再借用 POST 的蓝色', () => {
    for (const method of ['HEAD', 'OPTIONS', 'TRACE', '', undefined]) {
      expect(httpMethodKey(method)).toBe('other')
      expect(httpMethodTone(method)).toBe('slate')
    }
  })

  it('方法名大小写与空白不影响归类', () => {
    expect(httpMethodKey(' get ')).toBe('get')
    expect(httpMethodTone('post')).toBe('blue')
  })
})
