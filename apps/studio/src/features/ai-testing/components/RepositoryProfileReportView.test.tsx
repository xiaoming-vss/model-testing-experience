import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import type { RepositoryProfile } from '../types'
import { RepositoryProfileReportView } from './RepositoryProfileReportView'

afterEach(cleanup)

const profile: RepositoryProfile = {
  overallSummary: '当前需求主要涉及后端订单服务，另有一个无法读取的仓库。',
  repositories: [
    {
      repositoryId: 'repo-1',
      pathWithNamespace: 'team/order-service',
      role: 'backend',
      responsibilitySummary: '提供订单创建与查询接口',
      techStack: ['Java', 'Spring Boot'],
      keyPaths: ['src/main/java'],
      confidence: 0.86,
      evidence: ['pom.xml', 'controller/'],
    },
    {
      repositoryId: 'repo-2',
      pathWithNamespace: 'team/admin-web',
      role: 'unknown',
      responsibilitySummary: '无法读取该仓库，未进行画像分析',
      techStack: [],
      keyPaths: [],
      confidence: 0,
      evidence: [],
    },
  ],
}

it('展示整体画像指标与仓库档案，技术栈、目录和证据无需展开', () => {
  render(
    <RepositoryProfileReportView
      profile={profile}
      profileErrors={{ 'repo-2': '工作分支不存在或无权限' }}
      candidateLabel="v1"
    />,
  )

  expect(screen.getByText('整体画像')).toBeVisible()
  expect(screen.getByText(profile.overallSummary)).toBeVisible()
  expect(screen.getByText('v1')).toBeVisible()
  expect(screen.getByLabelText('2 个仓库')).toHaveTextContent('2')
  expect(screen.getByText('关联仓库')).toBeVisible()
  expect(screen.getByText('角色分布')).toBeVisible()
  expect(screen.getByText('后端 1')).toBeVisible()
  expect(screen.getByText('平均置信度')).toBeVisible()
  expect(screen.getAllByText('86%')).toHaveLength(2)
  expect(screen.queryByText('43%')).not.toBeInTheDocument()

  expect(screen.getByText('team/order-service')).toBeVisible()
  expect(screen.getByText('team/admin-web')).toBeVisible()
  expect(screen.getByText('后端')).toBeVisible()
  expect(screen.getByText('未知')).toBeVisible()
  expect(screen.getByText('提供订单创建与查询接口')).toBeVisible()
  expect(screen.getByText('Java')).toBeVisible()
  expect(screen.getByText('Spring Boot')).toBeVisible()
  expect(screen.getByText('src/main/java')).toBeVisible()
  expect(screen.getByText('pom.xml')).toBeVisible()
  expect(screen.getByText('controller/')).toBeVisible()

  expect(screen.getByText('仓库读取失败')).toBeVisible()
  expect(screen.getByText(/工作分支不存在或无权限/)).toBeVisible()
  expect(screen.getByRole('button', { name: '复制仓库路径 team/order-service' })).toBeVisible()
  expect(screen.getByRole('button', { name: '复制仓库路径 team/admin-web' })).toBeVisible()
  expect(document.querySelector('.ant-table-row-expand-icon')).toBeNull()
})

it('空画像展示空态', () => {
  render(<RepositoryProfileReportView profile={{ repositories: [], overallSummary: '' }} />)
  expect(screen.getByText('暂无仓库画像')).toBeVisible()
})
