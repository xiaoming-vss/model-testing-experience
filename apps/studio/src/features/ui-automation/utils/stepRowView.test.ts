import { describe, expect, it } from 'vitest'

import { buildUiStepRowView } from './stepRowView'

describe('步骤详情表单展示推导', () => {
  it('没有关键字时默认隐藏条件字段并回退到通用操作值文案', () => {
    const row = buildUiStepRowView({ enabled: true })

    expect(row).toEqual({
      requiresLocator: false,
      usesComparator: false,
      showLocatorFields: false,
      showOperationField: false,
      showLocatorTypeField: false,
      operationFieldLabel: '操作值',
      operationFieldPlaceholder: '例如：tester',
    })
  })

  it('open 这类不需要定位器的关键字只展示操作值与页面 URL 标签', () => {
    const row = buildUiStepRowView({ keyword: 'open', operationValue: 'http://localhost:5173/login', enabled: true })

    expect(row.requiresLocator).toBe(false)
    expect(row.showLocatorFields).toBe(false)
    expect(row.showLocatorTypeField).toBe(false)
    expect(row.showOperationField).toBe(true)
    expect(row.operationFieldLabel).toBe('操作值（页面 URL）')
    expect(row.operationFieldPlaceholder).toContain('https://')
  })

  it('必须定位的关键字展示定位方式与定位值，且不额外展示操作值', () => {
    const row = buildUiStepRowView({ keyword: 'click', enabled: true })

    expect(row.requiresLocator).toBe(true)
    expect(row.showLocatorFields).toBe(true)
    expect(row.showLocatorTypeField).toBe(true)
    expect(row.showOperationField).toBe(false)
  })

  it('带比较器的断言关键字同时开启比较器与操作值展示', () => {
    const row = buildUiStepRowView({ keyword: 'assert_url', comparator: 'contains', operationValue: '/dashboard', enabled: true })

    expect(row.usesComparator).toBe(true)
    expect(row.showOperationField).toBe(true)
    expect(row.operationFieldLabel).toBe('操作值（期望 URL）')
  })

  it('已填的定位值或操作值会让对应字段继续可见', () => {
    const withLocatorValue = buildUiStepRowView({ keyword: 'open', locatorValue: '#app', enabled: true })
    expect(withLocatorValue.showLocatorFields).toBe(true)
    expect(withLocatorValue.showLocatorTypeField).toBe(false)

    const withLocatorType = buildUiStepRowView({ keyword: 'open', locatorType: 'css', enabled: true })
    expect(withLocatorType.showLocatorFields).toBe(true)
    expect(withLocatorType.showLocatorTypeField).toBe(true)

    const withOperationValue = buildUiStepRowView({ keyword: 'click', operationValue: 'extra', enabled: true })
    expect(withOperationValue.showOperationField).toBe(true)
  })
})
