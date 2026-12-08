import { expect, it } from 'vitest'
import { ApiError } from '@/shared/api/request'
import { configErrorLabel } from './useInterfaceConfig'

it.each([
  ['empty_repository_scope', '请维护仓库关联后重新生成新版本'],
  ['api_interface_match_disabled', '请管理员开启自动匹配后重新生成新版本'],
  ['interface_unavailable', '请重新生成新版本或联系管理员维护接口定义'],
] as const)('labels %s without promising the removed library entry', (reason, expected) => {
  expect(configErrorLabel(new ApiError('fallback', 409, 409, { reason }))).toContain(expected)
})
