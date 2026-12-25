import type { FormInstance } from 'antd'
import {
  isValidUiIntegerOrVariable,
  isValidUiOpenUrl,
  isValidUiStepComparator,
  isValidUiStepKeyword,
  isValidUiStepLocatorType,
  requiresUiStepLocator,
  usesUiStepComparator,
} from '../config/stepConfig'

const REQUIRED_VALUE_LABELS: Record<string, string> = {
  input: '输入值',
  press: '按键或组合键',
  wait_text: '等待文本',
  assert_text: '期望文本',
  assert_url: '期望 URL',
}

export function validateStepKeyword(_: unknown, value: string | undefined) {
  if (!value || isValidUiStepKeyword(value)) return Promise.resolve()
  return Promise.reject(new Error('当前关键字不受支持，请重新选择'))
}

export function validateStepLocatorType(getFieldValue: FormInstance['getFieldValue'], stepName: number) {
  return (_: unknown, value: string | undefined) => {
    const keyword = getFieldValue(['steps', stepName, 'keyword']) as string | undefined
    if (!requiresUiStepLocator(keyword)) return Promise.resolve()
    if (!value?.trim()) return Promise.reject(new Error('当前关键字需要选择定位方式'))
    if (!isValidUiStepLocatorType(value)) return Promise.reject(new Error('当前定位方式不受支持，请重新选择'))
    return Promise.resolve()
  }
}

export function validateStepLocatorValue(getFieldValue: FormInstance['getFieldValue'], stepName: number) {
  return (_: unknown, value: string | undefined) => {
    const keyword = getFieldValue(['steps', stepName, 'keyword']) as string | undefined
    if (!requiresUiStepLocator(keyword) || value?.trim()) return Promise.resolve()
    return Promise.reject(new Error('当前关键字需要填写定位值'))
  }
}

export function validateBaseUrlSlash(_: unknown, value: string | undefined) {
  if (value && /\{\{\s*baseUrl\s*\}\}(?![/?#]|$)/.test(value.trim())) {
    return Promise.reject(new Error('{{baseUrl}} 后面建议加 /，避免和域名拼在一起'))
  }
  return Promise.resolve()
}

export function validateStepOperationValue(getFieldValue: FormInstance['getFieldValue'], stepName: number) {
  return (_: unknown, value: string | undefined) => {
    const keyword = getFieldValue(['steps', stepName, 'keyword']) as string | undefined
    const trimmed = value?.trim()
    if (keyword === 'open') {
      if (!trimmed || !isValidUiOpenUrl(trimmed)) {
        return Promise.reject(new Error('open 步骤请填写完整 URL 或 {{baseUrl}} 模板'))
      }
      return Promise.resolve()
    }
    if (keyword && REQUIRED_VALUE_LABELS[keyword] && !trimmed) {
      return Promise.reject(new Error(`${keyword} 步骤请填写${REQUIRED_VALUE_LABELS[keyword]}`))
    }
    if (keyword === 'sleep' || keyword === 'assert_visible' || keyword === 'assert_hidden') {
      if (!trimmed) return Promise.reject(new Error(`${keyword} 步骤请填写毫秒数`))
      if (!isValidUiIntegerOrVariable(trimmed)) {
        return Promise.reject(new Error(`${keyword} 步骤请填写非负整数毫秒数或变量模板`))
      }
    }
    return Promise.resolve()
  }
}

export function validateStepComparator(getFieldValue: FormInstance['getFieldValue'], stepName: number) {
  return (_: unknown, value: string | undefined) => {
    const keyword = getFieldValue(['steps', stepName, 'keyword']) as string | undefined
    if (!usesUiStepComparator(keyword)) return Promise.resolve()
    if (!value?.trim()) return Promise.reject(new Error('当前断言步骤需要选择比较器'))
    if (!isValidUiStepComparator(value)) return Promise.reject(new Error('当前比较器不受支持，请重新选择'))
    return Promise.resolve()
  }
}

export function validateSaveVarName(_: unknown, value: string | undefined) {
  const name = value?.trim() ?? ''
  if (!name) return Promise.resolve()
  if (/[{}|]/.test(name) || /\s/.test(name)) return Promise.reject(new Error('变量名不能包含空白、{ } 或 |'))
  if (name === 'baseUrl') return Promise.reject(new Error('baseUrl 是内置变量名'))
  if (name.startsWith('$') || name.startsWith('data.')) return Promise.reject(new Error('变量名不能以 $ 或 data. 开头'))
  return Promise.resolve()
}

export function validateSaveLocatorValue(getFieldValue: FormInstance['getFieldValue'], stepName: number, saveName: number) {
  return (_: unknown, value: string | undefined) => {
    const path = ['steps', stepName, 'saveTo', saveName] as const
    const locatorType = getFieldValue([...path, 'locatorType']) as string | undefined
    const source = getFieldValue([...path, 'source']) as string | undefined
    const locatorValue = value?.trim() ?? ''
    if (source === 'url') return Promise.resolve()
    if (/\{\{/.test(locatorValue)) return Promise.reject(new Error('提取定位不支持变量'))
    if (Boolean(locatorType?.trim()) !== Boolean(locatorValue)) {
      return Promise.reject(new Error('定位方式与定位值需要同时填写或同时留空'))
    }
    const stepLocatorType = getFieldValue(['steps', stepName, 'locatorType']) as string | undefined
    const stepLocatorValue = getFieldValue(['steps', stepName, 'locatorValue']) as string | undefined
    if (!locatorType?.trim() && !locatorValue && !(stepLocatorType?.trim() && stepLocatorValue?.trim())) {
      return Promise.reject(new Error('本步骤没有可继承的定位，请填写定位方式与定位值'))
    }
    return Promise.resolve()
  }
}

export function validateSaveAttribute(getFieldValue: FormInstance['getFieldValue'], stepName: number, saveName: number) {
  return (_: unknown, value: string | undefined) => {
    const source = getFieldValue(['steps', stepName, 'saveTo', saveName, 'source']) as string | undefined
    if (source === 'attribute' && !value?.trim()) return Promise.reject(new Error('属性来源必须填写属性名'))
    return Promise.resolve()
  }
}
