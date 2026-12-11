import { Alert, Button, Modal, Skeleton } from 'antd'
import { useEffect, useId, useRef, useState } from 'react'
import { ApiError } from '@/shared/api/request'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import type { ExtractionTarget, MatchCandidate, MatchRun } from '../api/apiInterfaceMatch.api'
import {
  describeLegacyMatchError,
  legacyMatchErrorLabel,
  useLegacyMatchHistory,
} from '../hooks/useLegacyMatchHistory'
import { usePersonalLlmChoice } from '../hooks/usePersonalLlmChoice'
import { actionLabel, dependencyLabels, interfaceKey } from '../utils/apiMatchPresentation'
import { MatchGaps } from './ApiMatchGaps'
import { matchActionsClass, matchHeadingClass, matchListClass, matchPlainListClass, matchToolbarClass } from './apiMatchLayout'

const modalClassNames = {
  container: 'flex max-h-[calc(100dvh-64px)] flex-col p-4 max-narrow-sm:max-h-[calc(100dvh-24px)] max-narrow-sm:p-3',
  header: 'shrink-0',
  body: 'min-h-0 overflow-y-auto',
  footer: 'shrink-0',
}

const repositoryStatus = {
  complete: '已查询',
  empty: '目录为空',
  failed: '查询失败',
  binding_stale: '绑定已失效',
  limited: '超出检索上限',
}

const runStatus = {
  queued: '等待匹配',
  running: '正在匹配接口',
  awaiting_confirmation: '待确认（历史只读）',
  confirmed: '已确认',
  failed: '匹配失败',
}

const originLabels = {
  preselected: '预选',
  candidate: '候选选择',
  manual_supplement: '人工补选',
}

function confirmedTarget(confirmed: MatchRun['confirmation'], failureAttemptId?: string) {
  if (!confirmed) return
  const { confirmationId, extractionAttemptId, latestExtractionAttempt } = confirmed
  if (latestExtractionAttempt?.confirmationId === confirmationId) {
    return {
      confirmationId,
      attemptId: latestExtractionAttempt.attemptId,
      failed: ['failed', 'error', 'canceled'].includes(latestExtractionAttempt.status),
    }
  }
  return {
    confirmationId,
    attemptId: extractionAttemptId,
    failed: latestExtractionAttempt === undefined && failureAttemptId === extractionAttemptId,
  }
}

function RepositoryCoverage({ repositories }: { repositories: MatchRun['repositories'] }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const reasons = (['limited', 'failed', 'binding_stale'] as const).flatMap(status => {
    const count = repositories.filter(item => item.status === status).length
    return count ? [`${count} 个仓库${repositoryStatus[status]}`] : []
  })
  return (
    <section aria-label="软件仓库检索范围" className="rounded-lg border border-(--app-surface-border) px-3 py-2">
      <div className={matchToolbarClass}>
        {reasons.length ? (
          <div className={`${matchActionsClass} items-center`}>
            <strong className="tp-tone-tag tone-amber">检索范围不完整</strong>
            <span>{reasons.join('，')}</span>
          </div>
        ) : <strong>软件仓库检索范围</strong>}
        <Button size="small" aria-expanded={open} aria-controls={id} onClick={() => setOpen(value => !value)}>
          {open ? '收起仓库状态' : `查看仓库状态（${repositories.length}）`}
        </Button>
      </div>
      <div id={id} hidden={!open} className="pt-2">
        {repositories.length ? (
          <ul className={matchPlainListClass}>
            {repositories.map((item, index) => (
              <li key={item.softwareRepositoryId ?? index}
                className="flex flex-wrap justify-between gap-2 border-t border-(--app-list-row-border) py-2">
                <span>{item.name || item.softwareRepositoryId || '仓库名称未返回'}</span>
                <span className={`tp-tone-tag tone-${item.status === 'complete' ? 'green' : item.status === 'empty' ? 'slate' : 'amber'}`}>
                  {repositoryStatus[item.status]}
                </span>
              </li>
            ))}
          </ul>
        ) : <p className="my-2">服务端未返回仓库检索记录。</p>}
      </div>
    </section>
  )
}

function ReadOnlyScenarioList({ candidate }: { candidate: MatchCandidate }) {
  const catalog = new Map(candidate.catalog.map(item => [interfaceKey(item.interfaceId, item.recordVersion), item]))
  const labels = new Map(candidate.scenarios.flatMap(s => s.actions.map(a => [a.actionId, actionLabel(a)])))
  const invalidated = new Map(candidate.invalidations.filter(item => item.actionId).map(item => [item.actionId, item]))

  if (!candidate.scenarios.length) {
    return <Alert type="info" showIcon title="该历史匹配记录没有可展示的场景明细。" />
  }

  return (
    <section aria-label="历史场景只读明细" className="grid min-w-0 gap-2">
      <h3 className={matchHeadingClass}>历史场景与已选接口（只读）</h3>
      <ul className={`${matchPlainListClass} grid gap-2`}>
        {candidate.scenarios.map(scenario => {
          const requiredCount = scenario.actions.filter(action => action.required).length
          const selectedCount = scenario.actions.filter(action => candidate.selections[action.actionId]).length
          const gaps = [...scenario.unresolved, ...candidate.coverageGaps.filter(gap => gap.scenarioId === scenario.scenarioId)]
          return (
            <li key={scenario.scenarioId} className="grid min-w-0 gap-2 rounded-lg border border-(--app-surface-border) bg-(--srf-card) p-3">
              <div className={matchToolbarClass}>
                <strong>{scenario.title}</strong>
                <span className="text-xs text-(--srf-text-secondary) tabular-nums">
                  已选 {selectedCount}/{scenario.actions.length} 个动作（必需 {requiredCount} 个）
                </span>
              </div>
              <ul className={`${matchPlainListClass} grid gap-1.5`}>
                {[...scenario.actions].sort((a, b) => a.order - b.order).map(action => {
                  const selection = candidate.selections[action.actionId]
                  const entry = selection ? catalog.get(interfaceKey(selection.interfaceId, selection.recordVersion)) : undefined
                  const stale = invalidated.get(action.actionId)
                  return (
                    <li key={action.actionId} className="border-t border-(--app-list-row-border) pt-1.5 text-xs">
                      <div className={matchActionsClass}>
                        <span className="font-medium text-(--srf-text)">{actionLabel(action)}</span>
                        <span className="tp-tone-tag tone-slate">{action.required ? '必需' : '可选'}</span>
                        {selection ? (
                          <span className={`tp-tone-tag tone-${stale ? 'amber' : 'slate'}`}>
                            {stale ? '选择已漂移' : originLabels[selection.origin]}
                          </span>
                        ) : (
                          <span className="text-(--srf-text-muted)">未选择接口</span>
                        )}
                      </div>
                      {selection ? (
                        <div className="mt-0.5 text-(--srf-text-secondary)">
                          <span>{entry?.name || selection.interfaceId}</span>
                          {entry ? <> · <code>{entry.method} {entry.fullPath}</code></> : null}
                          {' · '}记录 v{selection.recordVersion}
                        </div>
                      ) : null}
                      {stale ? (
                        <div className="mt-0.5 text-(--app-status-warning-text)">
                          {legacyMatchErrorLabel(stale.reason) ?? '接口选择需复核'}
                          {stale.actualVersion ? ` v${stale.expectedVersion} → v${stale.actualVersion}` : ''}
                        </div>
                      ) : null}
                    </li>
                  )
                })}
              </ul>
              {scenario.dependencies.length ? (
                <details className="text-xs">
                  <summary className="cursor-pointer">跨请求依赖（{scenario.dependencies.length}）</summary>
                  <ul className={matchListClass}>
                    {scenario.dependencies.map((edge, index) => (
                      <li key={index}>
                        {labels.get(edge.fromActionId) ?? edge.fromActionId} → {labels.get(edge.toActionId) ?? edge.toActionId} · {dependencyLabels[edge.kind]}
                        {edge.binding?.valueName ? `（${edge.binding.valueName}）` : ''}
                      </li>
                    ))}
                  </ul>
                </details>
              ) : null}
              <MatchGaps gaps={gaps} labels={labels} />
            </li>
          )
        })}
      </ul>
    </section>
  )
}

function LegacyRunDetails({
  selectedRun,
  failureAttemptId,
  canExecute,
  locked,
  ready,
  hasPending,
  fetching,
  generationDisabled,
  onRefetch,
  onOpenExtraction,
  onRetry,
}: {
  selectedRun: MatchRun
  failureAttemptId?: string
  canExecute: boolean
  locked: boolean
  ready: boolean
  hasPending: boolean
  fetching: boolean
  generationDisabled: boolean
  onRefetch: () => void
  onOpenExtraction?: (target: ExtractionTarget) => void
  onRetry: (failedAttemptId: string) => void
}) {
  const confirmed = selectedRun.confirmation
  const target = confirmedTarget(confirmed, failureAttemptId)
  const freshnessStale = selectedRun.freshness !== 'current'

  return (
    <>
      <div className={matchToolbarClass}>
        <div role="status" className={`${matchActionsClass} items-center`}>
          <span className="tp-tone-tag tone-blue">{runStatus[selectedRun.status]}</span>
          {freshnessStale ? <span className="tp-tone-tag tone-amber">来源需复核</span> : null}
          <span className="font-mono text-xs text-(--srf-text-secondary)">运行 {selectedRun.runId}</span>
          {confirmed ? (
            <span className="font-mono text-xs text-(--srf-text-secondary)">确认 {confirmed.confirmationId}</span>
          ) : null}
        </div>
        <Button size="small" disabled={locked} loading={fetching} onClick={onRefetch}>
          刷新状态
        </Button>
      </div>

      {selectedRun.repositories.length > 0 ? <RepositoryCoverage repositories={selectedRun.repositories} /> : null}

      {selectedRun.status === 'failed' ? (
        <Alert showIcon type="warning" title={legacyMatchErrorLabel(selectedRun.failureReason) ?? '历史接口匹配未完成。'} />
      ) : null}

      {selectedRun.invalidations.filter(item => !item.actionId).map((item, index) => (
        <Alert key={index} type="warning" showIcon title={legacyMatchErrorLabel(item.reason) ?? '匹配来源需复核'}
          description={item.previousActionId ? `原动作 ${item.previousActionId}` : undefined} />
      ))}

      {target ? (
        <div className={`${matchActionsClass} items-center`}>
          <Button disabled={locked} onClick={() => onOpenExtraction?.({
            attemptId: target.attemptId,
            confirmationId: target.confirmationId,
          })}>
            查看接口配置提取
          </Button>
          {canExecute && target.failed && !freshnessStale && !generationDisabled ? (
            <Button type="primary" disabled={locked || !ready || hasPending}
              onClick={() => onRetry(target.attemptId)}>
              重试原范围配置提取
            </Button>
          ) : null}
        </div>
      ) : null}

      {selectedRun.candidateId ? <ReadOnlyScenarioList candidate={selectedRun} /> : null}
    </>
  )
}

export function LegacyMatchHistoryModal({
  open,
  projectId,
  requirementId,
  actorId,
  runId,
  expectedConfirmationId,
  failureAttemptId,
  chooseConnection,
  onClose,
  onOpenExtraction,
}: {
  open: boolean
  projectId: string
  requirementId: string
  actorId?: string
  runId?: string
  expectedConfirmationId?: string
  failureAttemptId?: string
  chooseConnection?: (options?: { alwaysConfirm?: boolean }) => Promise<string>
  onClose: () => void
  onOpenExtraction?: (target: ExtractionTarget) => void
}) {
  const paneActive = usePaneActive()
  const active = open && paneActive
  const access = useProjectAccess(projectId)
  const fallbackLlm = usePersonalLlmChoice(projectId)
  const history = useLegacyMatchHistory(requirementId, actorId, active, runId)
  const [choosing, setChoosing] = useState(false)
  const [choiceError, setChoiceError] = useState<unknown>()
  const errorRef = useRef<HTMLDivElement>(null)

  const { read, run, mutation } = history
  const error = read.error ?? choiceError ?? history.commandError ?? mutation.error
  const locked = choosing || mutation.isPending || history.pending?.state === 'sending'
  const notFound = read.error instanceof ApiError && read.error.status === 404
  const unauthorized = read.error instanceof ApiError && (read.error.status === 401 || read.error.status === 403)
  const selectedRun = unauthorized || notFound ? undefined : run
  const canExecute = access.can('execute')
  const confirmationMismatch = Boolean(
    expectedConfirmationId && selectedRun && selectedRun.confirmation?.confirmationId !== expectedConfirmationId,
  )

  useEffect(() => { if (error) errorRef.current?.focus() }, [error])
  useEffect(() => {
    if (active && mutation.data) onOpenExtraction?.(mutation.data)
  }, [active, mutation.data, onOpenExtraction])

  async function triggerRetryExtraction(failedAttemptId: string) {
    setChoosing(true)
    setChoiceError(undefined)
    try {
      const picker = chooseConnection ?? fallbackLlm.choose
      const connectionId = await picker({ alwaysConfirm: true })
      history.retryExtraction(connectionId, failedAttemptId)
    } catch (reason) {
      if (!(reason instanceof Error) || !['已取消操作', '已取消上一次操作', '页面已关闭'].includes(reason.message)) {
        setChoiceError(reason)
      }
    } finally {
      setChoosing(false)
    }
  }

  return (
    <Modal
      open={active}
      centered
      width={920}
      title={runId ? `历史接口匹配（${runId.slice(0, 8)}）` : '历史接口匹配记录'}
      onCancel={locked ? undefined : onClose}
      closable={!locked}
      keyboard={!locked}
      mask={{ closable: false }}
      classNames={modalClassNames}
      footer={
        <div className="flex flex-wrap justify-end gap-2">
          <Button disabled={locked} onClick={onClose}>关闭</Button>
        </div>
      }
    >
      <div className="tp-surface grid min-w-0 gap-3 px-1 py-1 [overflow-wrap:anywhere]" aria-busy={locked || read.isPending}>
        <Alert
          type="info"
          showIcon
          title="旧版场景匹配已切换为历史只读"
          description="旧版场景启动、选择编辑、重匹配与新确认入口已退役；新配置请使用统一接口配置。已确认的历史匹配如最近一次提取失败，仍可按原确认范围重试提取。"
        />

        {read.isPending && !read.error ? <Skeleton paragraph={{ rows: 2 }} /> : null}

        {error || history.pending?.state === 'unknown' ? (
          <div tabIndex={-1} ref={errorRef}>
            <Alert
              showIcon
              type={notFound ? 'info' : 'warning'}
              title={
                notFound
                  ? '未找到指定的历史匹配记录。'
                  : error
                    ? describeLegacyMatchError(error)
                    : '上次提取重试请求的结果暂未确认，请按原请求重试。'
              }
            />
            <div className={`${matchActionsClass} mt-2`}>
              {read.isError && !notFound && !unauthorized ? (
                <Button size="small" onClick={() => void read.refetch()}>重试读取</Button>
              ) : null}
              {history.pending?.state === 'unknown' ? (
                <Button size="small" disabled={locked || !canExecute || read.isFetching || unauthorized}
                  onClick={history.retryCommand}>
                  重试上次请求
                </Button>
              ) : null}
            </div>
          </div>
        ) : null}

        {confirmationMismatch ? (
          <Alert
            type="warning"
            showIcon
            title={`当前展示的是最新历史匹配记录，与所选确认 ${expectedConfirmationId} 不同`}
            description="历史匹配接口仅返回最新记录；如需使用所选确认的接口清单，请返回统一接口配置点击「复制为新候选」。"
          />
        ) : null}

        {!selectedRun && read.isSuccess ? (
          <Alert type="info" showIcon title="当前需求没有可读取的历史接口匹配记录。" />
        ) : null}

        {selectedRun ? (
          <LegacyRunDetails
            selectedRun={selectedRun}
            failureAttemptId={failureAttemptId}
            canExecute={canExecute}
            locked={locked}
            ready={history.ready}
            hasPending={Boolean(history.pending)}
            fetching={read.isFetching}
            generationDisabled={history.generationDisabled}
            onRefetch={() => void read.refetch()}
            onOpenExtraction={onOpenExtraction}
            onRetry={failedAttemptId => void triggerRetryExtraction(failedAttemptId)}
          />
        ) : null}
      </div>
      {active && !chooseConnection ? fallbackLlm.dialog : null}
    </Modal>
  )
}
