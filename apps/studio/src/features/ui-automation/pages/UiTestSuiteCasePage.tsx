import { HistoryOutlined, PlayCircleOutlined, PlusOutlined } from '@ant-design/icons'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Alert, Button } from 'antd'
import { useState } from 'react'
import { useParams } from 'react-router-dom'
import { CaseReferencePicker } from '@/domain/cases/components/CaseReferencePicker'
import { api, listItems } from '@/services/api'
import '@/shared/styles/surface-tokens.css'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { UiBreadcrumb } from '../components/UiBreadcrumb'
import { UiEnvironmentSelect } from '../components/UiEnvironmentSelect'
import { UiMissingVariablesModal } from '../components/UiMissingVariablesModal'
import { UiSuiteCaseInspector } from '../components/UiSuiteCaseInspector'
import { UiSuiteCaseQueue } from '../components/UiSuiteCaseQueue'
import { UiSuiteRunHistory } from '../components/UiSuiteRunHistory'
import { UiSuiteRunReport } from '../components/UiSuiteRunReport'
import { useRunRecovery } from '../hooks/useRunRecovery'
import { useUiEnvironment } from '../hooks/useUiEnvironment'
import { useUiSuiteRuns } from '../hooks/useUiSuiteRuns'
import shellStyles from '../styles/ui-detail-shell.module.css'
import suiteStyles from '../styles/ui-suite.module.css'
import { formatUiRunRelativeTime } from '../utils/detailRunView'
import { uiDetailHeaderClass } from '../utils/uiDetailClasses'

export function UiTestSuiteCasePage() {
  const { suiteId = '' } = useParams()
  return <UiSuiteSession key={suiteId} suiteId={suiteId} />
}

function UiSuiteSession({ suiteId }: { suiteId: string }) {
  const [picker, setPicker] = useState(false)
  const [selectedItemId, setSelectedItemId] = useState('')
  const [transitionDir, setTransitionDir] = useState<'below' | 'above' | null>(null)
  const suite = useQuery({ queryKey: ['uiTestSuite', suiteId], queryFn: () => api.getUiTestSuite(suiteId) })
  const items = useQuery({ queryKey: ['uiSuiteItems', suiteId], queryFn: () => api.listUiSuiteItems(suiteId) })
  const rows = [...listItems(items.data)].sort((a, b) => a.orderNo - b.orderNo)
  const selected = rows.find((row) => row.itemId === selectedItemId) ?? rows[0]

  function handleSelectItem(nextId: string) {
    if (!selected || selected.itemId === nextId) return
    const prevIdx = rows.findIndex((row) => row.itemId === selected.itemId)
    const nextIdx = rows.findIndex((row) => row.itemId === nextId)
    setTransitionDir(nextIdx > prevIdx ? 'below' : 'above')
    setSelectedItemId(nextId)
  }
  const env = useUiEnvironment(suite.data?.projectId ?? '')
  const { view, openCreatedRun, latestSuiteRun } = useUiSuiteRuns(suiteId)
  const recovery = useRunRecovery(env)
  const run = useMutation({
    mutationFn: () => api.runUiTestSuite(suiteId, { environmentId: env.resolvedEnvironmentId }),
    onSuccess: (record) => (record.suiteRunId ? openCreatedRun(record.suiteRunId) : message.error('未获取到运行记录 ID')),
    onError: recovery.handleRunError,
  })
  const change = useMutation({
    mutationFn: (action: () => Promise<unknown>) => action(),
    onError: (error) => message.error(getErrorMessage(error)),
    onSuccess: async () => {
      setPicker(false)
      await Promise.all(['uiSuiteItems', 'uiTestSuites', 'uiTestSuite', 'uiCases', 'uiCase'].map((key) =>
        env.queryClient.invalidateQueries({ queryKey: [key] })))
    },
  })

  const disabled = !env.can('write') || change.isPending || !items.data
  const executable = rows.filter((row) => row.enabled && !row.invalidatedAt).length
  const invalidatedCount = rows.filter((row) => row.invalidatedAt).length
  const error = suite.error ?? items.error ?? env.environmentsQuery.error

  return (
    <div className={`workbench-page tp-surface flex min-h-0 flex-1 flex-col gap-3 overflow-auto p-3 ${suiteStyles.scope} ${shellStyles.scope}`}>
      {/* Single-row Suite Toolbar */}
      <header className={uiDetailHeaderClass}>
        <div className="tp-list-toolbar flex flex-wrap items-center gap-2.5">
          <UiBreadcrumb suite name={suite.data?.name ?? '加载中…'} />
          <span className={`tp-tone-tag tone-${view.readiness.tone}`} title={view.readiness.hint}>{view.readiness.label}</span>
          <span
            className="text-xs text-[var(--srf-text-muted)]"
            title={`${formatUiRunRelativeTime(latestSuiteRun?.startedAt)} · 运行将排除 ${invalidatedCount} 条失效用例`}
          >
            可执行 <strong className="text-[var(--srf-text)]">{executable}/{rows.length}</strong>
            {invalidatedCount > 0 ? ` · 排除 ${invalidatedCount} 失效` : ''}
          </span>
          <div className="ml-auto flex flex-wrap items-center gap-2">
            <UiEnvironmentSelect environment={env} />
            <Button disabled={disabled} icon={<PlusOutlined />} onClick={() => setPicker(true)}>引用用例</Button>
            <Button icon={<HistoryOutlined />} onClick={() => view.setSuiteRunHistoryOpen(true)}>运行记录</Button>
            <Button
              type="primary"
              icon={<PlayCircleOutlined />}
              loading={run.isPending}
              disabled={!env.can('execute') || !env.resolvedEnvironmentId || !executable || change.isPending}
              onClick={() => run.mutate()}
            >
              运行测试集
            </Button>
          </div>
        </div>
      </header>
      {error && <Alert type="error" title={getErrorMessage(error)} />}

      {/* Separated two-card workbench aligned with API suite detail */}
      <div className="grid min-h-[600px] flex-1 grid-cols-[var(--app-sidebar-width)_minmax(0,1fr)] items-stretch gap-3 max-[1180.01px]:grid-cols-1">
        <UiSuiteCaseQueue
          items={rows}
          selectedId={selected?.itemId}
          disabled={disabled}
          onSelect={handleSelectItem}
          onReorder={(order) => change.mutate(() => api.reorderUiSuiteItems(suiteId, order))}
          onAdd={() => setPicker(true)}
        />
        <UiSuiteCaseInspector
          selected={selected}
          suite={suite.data}
          environment={env}
          canExecute={env.can('execute')}
          disabled={disabled}
          transitionDir={transitionDir}
          onToggleEnabled={(target, enabled) => change.mutate(() => api.updateUiSuiteItem(suiteId, target.itemId, enabled))}
          onRemoveItem={(target) => change.mutate(() => api.deleteUiSuiteItem(suiteId, target.itemId))}
          onRunError={recovery.handleRunError}
        />
      </div>

      {picker && (
        <CaseReferencePicker
          target="suite"
          projectId={env.projectId}
          excluded={rows.map((item) => item.caseId)}
          pending={change.isPending}
          onClose={() => setPicker(false)}
          onConfirm={(ids) => change.mutate(() => api.addUiSuiteItems(suiteId, ids))}
        />
      )}
      <UiSuiteRunHistory {...view} />
      <UiSuiteRunReport {...view} canStop={env.can('execute')} />
      <UiMissingVariablesModal retry={() => run.mutate()} page={recovery} />
    </div>
  )
}
