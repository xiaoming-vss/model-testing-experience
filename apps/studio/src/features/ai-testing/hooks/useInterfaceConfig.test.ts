import { expect, it } from 'vitest'
import { ApiError } from '@/shared/api/request'
import { formatAttemptWarnings } from './useCaptureActivity'
import { configErrorLabel } from './useInterfaceConfig'

it.each([
  ['empty_repository_scope', '请维护仓库关联后重新匹配，或从项目接口库手动添加'],
  ['api_interface_match_disabled', '自动捕获暂未启用；可从项目接口库手动添加'],
  ['interface_unavailable', '选集包含不可用接口，请移出不可用接口或联系管理员维护接口定义'],
  ['dependency_definition_changed', '依赖接口定义已变更，请刷新并复核配置后再采用'],
  ['empty_interface_selection', '请至少保留一个可用接口后再采用'],
] as const)('labels %s with pure-capture guidance', (reason, expected) => {
  expect(configErrorLabel(new ApiError('fallback', 409, 409, { reason }))).toContain(expected)
})

it('formats partial_catalog and direct_reference_unresolved warnings with list-scope and manual-add guidance', () => {
  const messages = formatAttemptWarnings(['partial_catalog', 'direct_reference_unresolved', 'partial_catalog'])
  expect(messages).toHaveLength(2)
  expect(messages[0]).toContain('部分关联仓库的接口目录未完整查询')
  expect(messages[0]).toContain('手动添加')
  expect(messages[1]).toContain('部分接口引用未能自动唯一确认')
  expect(messages[1]).toContain('手动补充')
})
