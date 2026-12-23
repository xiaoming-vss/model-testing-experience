import { uiDetailHeaderClass } from '../utils/uiDetailClasses'
import { useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { useQuery, useMutation } from '@tanstack/react-query'
import { Alert, Button, Popconfirm, Switch, Table } from 'antd'
import { ArrowDownOutlined, ArrowUpOutlined, HistoryOutlined, PlusOutlined } from '@ant-design/icons'
import { api, listItems } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { CaseReferencePicker } from '@/domain/cases/components/CaseReferencePicker'
import { CaseInvalidatedTag } from '@/shared/components/CaseInvalidatedTag'
import { UiBreadcrumb } from '../components/UiBreadcrumb'
import { UiEnvironmentSelect } from '../components/UiEnvironmentSelect'
import { UiMissingVariablesModal } from '../components/UiMissingVariablesModal'
import { UiSuiteRunReport } from '../components/UiSuiteRunReport'
import { UiSuiteRunHistory } from '../components/UiSuiteRunHistory'
import { useUiEnvironment } from '../hooks/useUiEnvironment'
import { useRunRecovery } from '../hooks/useRunRecovery'
import { formatUiRunRelativeTime } from '../utils/detailRunView'
import { useUiSuiteRuns } from '../hooks/useUiSuiteRuns'
import type { UiSuiteItemView } from '../types'
import '@/shared/styles/surface-tokens.css'
import '@/shared/styles/list-table.css'

export function UiTestSuiteCasePage() {
  const { suiteId = '' } = useParams()
  return <UiSuiteSession key={suiteId} suiteId={suiteId} />
}

function UiSuiteSession({ suiteId }: { suiteId: string }) {
  const [picker, setPicker] = useState(false)
  const suite = useQuery({ queryKey: ['uiTestSuite', suiteId], queryFn: () => api.getUiTestSuite(suiteId) })
  const items = useQuery({ queryKey: ['uiSuiteItems', suiteId], queryFn: () => api.listUiSuiteItems(suiteId) })
  const rows = [...listItems(items.data)].sort((a, b) => a.orderNo - b.orderNo)
  const env = useUiEnvironment(suite.data?.projectId ?? '')
  const { view, openCreatedRun, latestSuiteRun } = useUiSuiteRuns(suiteId)
  const recovery = useRunRecovery(env)
  const run = useMutation({
    mutationFn: () => api.runUiTestSuite(suiteId, { environmentId: env.resolvedEnvironmentId }),
    onSuccess: record => record.suiteRunId ? openCreatedRun(record.suiteRunId) : message.error('未获取到运行记录 ID'),
    onError: recovery.handleRunError,
  })
  const change = useMutation({
    mutationFn: (action: () => Promise<unknown>) => action(),
    onError: error => message.error(getErrorMessage(error)),
    onSuccess: async () => {
      setPicker(false)
      await Promise.all(['uiSuiteItems', 'uiTestSuites', 'uiTestSuite', 'uiCases', 'uiCase'].map(key =>
        env.queryClient.invalidateQueries({ queryKey: [key] })))
    },
  })
  function move(from: number, to: number) {
    const ids = rows.map(item => item.itemId)
    ids.splice(to, 0, ...ids.splice(from, 1))
    change.mutate(() => api.reorderUiSuiteItems(suiteId, ids))
  }
  const disabled = !env.can('write') || change.isPending || !items.data
  const executable = rows.filter(row => row.enabled && !row.invalidatedAt).length
  const error = suite.error ?? items.error ?? env.environmentsQuery.error
  return <div className="workbench-page tp-surface tp-list-surface flex min-h-0 flex-1 flex-col gap-3 p-3">
    <header className={uiDetailHeaderClass}>
      <div className="tp-list-toolbar flex flex-wrap items-center justify-between gap-2">
        <UiBreadcrumb suite name={suite.data?.name ?? '加载中…'} />
        <span className={`tp-tone-tag tone-${view.readiness.tone}`} title={view.readiness.hint}>{view.readiness.label}</span>
        <span className="mr-auto text-xs text-[var(--srf-text-muted)]">{formatUiRunRelativeTime(latestSuiteRun?.startedAt)}</span>
        <Button icon={<HistoryOutlined />} onClick={() => view.setSuiteRunHistoryOpen(true)}>运行记录</Button>
      </div>
      <div className="flex flex-wrap items-center gap-2 border-t border-[var(--srf-divider)] px-4 py-3">
        <UiEnvironmentSelect environment={env} />
        <span className="mr-auto">可执行 {executable} / {rows.length} · 运行将排除 {rows.filter(row => row.invalidatedAt).length} 条失效用例</span>
        <Button disabled={disabled} icon={<PlusOutlined />} onClick={() => setPicker(true)}>从 UI 用例库勾选引用</Button>
        <Button type="primary" loading={run.isPending} disabled={!env.can('execute') || !env.resolvedEnvironmentId || !executable || change.isPending}
          onClick={() => run.mutate()}>运行测试集</Button>
      </div>
    </header>
    {error && <Alert type="error" title={getErrorMessage(error)} />}
    <section className="workbench-panel workbench-panel-flat tp-board tp-list-panel">
      <div className="tp-list-body"><div className="tp-list-scroll p-4">
        <Table<UiSuiteItemView> rowKey="itemId" className="tp-list-table" dataSource={rows} pagination={false} loading={items.isLoading}
          scroll={{ x: 820 }} locale={{ emptyText: '从 UI 用例库添加引用后即可运行' }} columns={[
            { title: '顺序', width: 128, render: (_, item, index) => <>{index + 1}
              <Button aria-label={`上移 ${item.caseName}`} type="text" icon={<ArrowUpOutlined />} disabled={disabled || !index} onClick={() => move(index, index - 1)} />
              <Button aria-label={`下移 ${item.caseName}`} type="text" icon={<ArrowDownOutlined />} disabled={disabled || index === rows.length - 1} onClick={() => move(index, index + 1)} />
            </> },
            { title: '用例名称', render: (_, item) => <><Link className="tp-list-name" to={`/ui-cases/${item.caseId}`}>{item.caseName}</Link> <CaseInvalidatedTag invalidatedAt={item.invalidatedAt} /></> },
            { title: '业务模块', dataIndex: 'module' }, { title: '前端应用', dataIndex: 'softwareRepositoryName' }, { title: '步骤', dataIndex: 'stepCount' },
            { title: '集内启用', render: (_, item) => <Switch aria-label={`启用 ${item.caseName}`} checked={item.enabled} disabled={disabled}
              onChange={enabled => change.mutate(() => api.updateUiSuiteItem(suiteId, item.itemId, enabled))} /> },
            { title: '操作', render: (_, item) => <Popconfirm title="移出引用？" description="保留 UI 用例库中的用例。" onConfirm={() => change.mutate(() => api.deleteUiSuiteItem(suiteId, item.itemId))}>
              <Button type="link" danger disabled={disabled}>移出</Button></Popconfirm> },
          ]} />
      </div></div>
    </section>
    {picker && <CaseReferencePicker target="suite" projectId={env.projectId} excluded={rows.map(item => item.caseId)}
      pending={change.isPending} onClose={() => setPicker(false)} onConfirm={ids => change.mutate(() => api.addUiSuiteItems(suiteId, ids))} />}
    <UiSuiteRunHistory {...view} />
    <UiSuiteRunReport {...view} canStop={env.can('execute')} />
    <UiMissingVariablesModal retry={() => run.mutate()} page={recovery} />
  </div>
}
