import { useQuery } from '@tanstack/react-query'
import { Alert, Button, Descriptions, Drawer, Spin } from 'antd'
import { Link } from 'react-router-dom'
import { api } from '@/services/api'
import { getErrorMessage } from '@/utils/format'
import { CaseInvalidatedTag } from '@/shared/components/CaseInvalidatedTag'
import { useUiEnvironment } from '../hooks/useUiEnvironment'
import { useUiCaseDebug } from '../hooks/useUiCaseDebug'
import { useRunRecovery } from '../hooks/useRunRecovery'
import { UiCaseBindings } from './UiCaseBindings'
import { UiEnvironmentSelect } from './UiEnvironmentSelect'
import { UiMissingVariablesModal } from './UiMissingVariablesModal'
import { UiRunInspector } from './UiRunInspector'
import { parseStepsJson } from '../utils/uiTestCaseEditor'
import shellStyles from '../styles/ui-detail-shell.module.css'
import type { UiTestCase } from '../types'

export function UiCaseDrawer({ caseId, close }: { caseId: string; close: () => void }) {
  const detail = useQuery({ queryKey: ['uiCase', caseId], queryFn: () => api.getUiCase(caseId) })
  return <Drawer open size={440} className={`tp-surface ${shellStyles.scope}`} title={detail.data?.name ?? 'UI 用例详情'} onClose={close}
    extra={<Link to={`/ui-cases/${caseId}`}>编辑步骤</Link>}>
    {detail.error ? <Alert type="error" title={getErrorMessage(detail.error)} /> : detail.data ? <Details item={detail.data} /> : <Spin />}
  </Drawer>
}

function Details({ item }: { item: UiTestCase }) {
  const env = useUiEnvironment(item.projectId)
  const recovery = useRunRecovery(env)
  const debug = useUiCaseDebug(env, item.caseId, recovery.handleRunError)
  return <div className="grid min-w-0 gap-5">
    <Descriptions size="small" column={1} items={[
      { label: '前端应用', children: item.softwareRepositoryName || '未关联' },
      { label: '业务模块', children: item.module || '未分组' },
      { label: '来源需求', children: item.requirementName || '未关联' },
      { label: '状态', children: item.invalidatedAt ? <CaseInvalidatedTag invalidatedAt={item.invalidatedAt} /> : '有效' },
    ]} />
    <div className="flex flex-wrap items-center gap-2 py-1">
      <UiEnvironmentSelect environment={env} />
      <Button type="primary" disabled={!env.can('execute') || Boolean(item.invalidatedAt) || !env.resolvedEnvironmentId}
        loading={debug.debugRunMutation.isPending} onClick={debug.startDebug}>独立调试运行</Button>
    </div>
    {debug.currentRun && <UiRunInspector run={debug.currentRun} canStop={env.can('execute')} viewportText="默认视口" screenshotText="默认截图策略"
      refreshing={debug.uiTestCaseRunQuery.isFetching} onRefreshRun={debug.handleRefreshUiRunDetail} />}
    <section><strong>步骤预览（{item.stepCount}）</strong>
      <ol className="mt-2 list-decimal space-y-2 pl-5">
        {parseStepsJson(item.stepsJson).map((step, index) => <li key={index} className="break-all">
          {step.stepName || step.keyword} {step.enabled === false && '（停用）'}
          <div className="mt-1 text-xs text-[var(--srf-text-secondary)]">{[step.keyword, step.locatorType, step.locatorValue, step.comparator, step.operationValue].filter(Boolean).join(' · ')}</div>
        </li>)}
      </ol>
    </section>
    <UiCaseBindings item={item} canWrite={env.can('write')} />
    <section className="grid min-w-0 gap-2"><strong>引用测试集（{item.suiteRefs.length}）</strong>
      {item.suiteRefs.map(ref => <Link key={ref.itemId} to={`/ui-automation/suites/${ref.suiteId}`}>{ref.suiteName} · #{ref.orderNo} {ref.enabled ? '' : '已停用'}</Link>)}
    </section>
    <UiMissingVariablesModal retry={() => debug.startDebug()} page={recovery} />
  </div>
}
