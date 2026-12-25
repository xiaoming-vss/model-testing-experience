import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { useState } from 'react'
import { afterEach, expect, it } from 'vitest'
import { buildGeneratedCasesModel } from '../utils/generatedCasesModel'
import { FunctionImportSelectionTree } from './FunctionImportSelectionTree'

const model = buildGeneratedCasesModel(JSON.stringify({
  cases: [
    { case_module: '登录', case_type: '主流程', case_title: '密码登录', priority: 'P1' },
    { case_module: '登录', case_type: '主流程', case_title: '扫码登录' },
    { case_module: '登录', case_type: '异常', case_title: '密码错误' },
    { case_module: '注销', case_type: '其他', case_title: '退出' },
  ],
  historicalCaseFindings: [
    { caseId: 'C1', decision: 'modify', original: { title: '校验短信', module: '验证' } },
    { caseId: 'C2', decision: 'invalidate', original: { title: '校验邮箱', module: '验证' } },
    { caseId: 'C3', decision: 'reuse', original: { title: '校验令牌', module: '验证' } },
  ],
}), 'all', new Set(['new:3']))!

function Tree() {
  const [selected, setSelected] = useState<string[]>([])
  return <FunctionImportSelectionTree model={model} selectedFunctionKeys={selected} onChange={setSelected} />
}

const checkbox = (name: string) => screen.getByRole('checkbox', { name })
afterEach(cleanup)

it('模块、类型和用例逐层联动，已导入的分支不可再选', () => {
  render(<Tree />)
  expect(screen.getByText('P1')).toBeVisible()
  expect(screen.getByText('已导入')).toBeVisible()
  for (const name of ['模块：注销', '用例类型：其他', '用例：退出']) expect(checkbox(name)).toBeDisabled()
  fireEvent.click(checkbox('用例：密码登录'))
  expect(checkbox('用例类型：主流程')).toBePartiallyChecked()
  expect(checkbox('模块：登录')).toBePartiallyChecked()
  fireEvent.click(checkbox('用例类型：主流程'))
  expect(checkbox('用例：扫码登录')).toBeChecked()
  expect(checkbox('模块：登录')).toBePartiallyChecked()
  fireEvent.click(checkbox('模块：登录'))
  expect(checkbox('用例：密码错误')).toBeChecked()
  expect(checkbox('模块：登录')).toBeChecked()
  expect(screen.getByText('本次已选 3 条 · 待导入 6 条 · 已导入 1 条')).toBeVisible()
  fireEvent.click(screen.getByRole('button', { name: '收起登录' }))
  expect(screen.queryByText('密码登录')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '展开登录' }))
  expect(checkbox('用例：密码登录')).toBeChecked()
  fireEvent.click(checkbox('模块：登录'))
  expect(checkbox('用例：密码登录')).not.toBeChecked()
})

it('按模块或标题检索并叠加变更类型，全选当前保留隐藏项，清空作用于整批', () => {
  render(<Tree />)
  const search = screen.getByPlaceholderText('搜索模块或用例标题')
  const query = (value: string) => fireEvent.change(search, { target: { value } })
  expect(screen.getByText('修改原用例 #C1')).toBeVisible()
  expect(screen.getByText('标记原用例 #C2 失效')).toBeVisible()
  expect(screen.getByText('复用原用例 #C3')).toBeVisible()
  query('扫码')
  fireEvent.click(checkbox('模块：登录'))
  query('验证')
  expect(screen.queryByText('扫码登录')).toBeNull()
  fireEvent.click(screen.getByText('修改 1'))
  expect(screen.queryByText('校验邮箱')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: '全选当前' }))
  expect(screen.getByText('新增 1 · 修改 1 · 建议失效 0 · 复用 0')).toBeVisible()
  expect(screen.getByText('有 1 条历史用例修改/建议失效默认未勾选，请核对后按需勾选导入')).toBeVisible()
  expect(screen.getByText('其余 4 条暂不导入，后续可随时继续分批导入')).toBeVisible()
  query('其他')
  expect(screen.getByText('没有匹配的用例')).toBeVisible()
  expect(screen.getByRole('button', { name: '全选当前' })).toBeDisabled()
  fireEvent.click(screen.getByRole('button', { name: /清\s*空/ }))
  query('')
  fireEvent.click(screen.getByText('全部 7'))
  expect(checkbox('模块：登录')).not.toBeChecked()
  expect(checkbox('用例：扫码登录')).not.toBeChecked()
  expect(checkbox('用例：校验短信')).not.toBeChecked()
  fireEvent.click(screen.getByRole('button', { name: '全选当前' }))
  expect(checkbox('用例：退出')).not.toBeChecked()
  expect(screen.getByText('本次已选 6 条 · 待导入 6 条 · 已导入 1 条')).toBeVisible()
  expect(screen.queryByText(/默认未勾选/)).toBeNull()
})
