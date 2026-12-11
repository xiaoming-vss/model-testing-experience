import { Alert, Button, Modal, Skeleton } from 'antd'
import { useEffect, useId, useRef, useState } from 'react'
import { ApiError } from '@/shared/api/request'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import type { ExtractionTarget, MatchRun } from '../api/apiInterfaceMatch.api'
import {
  describeLegacyMatchError,
  legacyMatchErrorLabel,
  useLegacyMatchHistory,
} from '../hooks/useLegacyMatchHistory'
import { usePersonalLlmChoice } from '../hooks/usePersonalLlmChoice'
import { LegacyMatchScenarioList } from './LegacyMatchScenarioList'
import { matchActionsClass, matchPlainListClass, matchToolbarClass } from './apiMatchLayout'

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

      {selectedRun.candidateId ? <LegacyMatchScenarioList candidate={selectedRun} /> : null}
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
  const history = useLegacyMatchHistory(requirementId, actorId, active, runId, expectedConfirmationId)
  const [choosing, setChoosing] = useState(false)
  const [choiceError, setChoiceError] = useState<unknown>()
  const errorRef = useRef<HTMLDivElement>(null)

  const { read, run, resolvedRunId, missingExactRunId, confirmationMismatch, mutation } = history
  const error = read.error ?? choiceError ?? history.commandError ?? mutation.error
  const locked = choosing || mutation.isPending || history.pending?.state === 'sending'
  const notFound = read.error instanceof ApiError && read.error.status === 404
  const unauthorized = read.error instanceof ApiError && (read.error.status === 401 || read.error.status === 403)
  const selectedRun = unauthorized || notFound || missingExactRunId || confirmationMismatch ? undefined : run
  const canExecute = access.can('execute')

  useEffect(() => { if (error) errorRef.current?.focus() }, [error])
  useEffect(() => {
    if (active && mutation.data) onOpenExtraction?.(mutation.data)
  }, [active, mutation.data, onOpenExtraction])

  async function triggerRetryExtraction(failedAttemptId: string) {
    if (missingExactRunId || confirmationMismatch) return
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
      title={resolvedRunId ? `历史接口匹配（${resolvedRunId.slice(0, 8)}）` : '历史接口匹配记录'}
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
      <div className="tp-surface grid min-w-0 gap-3 px-1 py-1 [overflow-wrap:anywhere]" aria-busy={locked || (!missingExactRunId && read.isPending)}>
        <Alert
          type="info"
          showIcon
          title="旧版场景匹配已切换为历史只读"
          description="旧版场景启动、选择编辑、重匹配与新确认入口已退役；新配置请使用统一接口配置。已确认的历史匹配如最近一次提取失败，仍可按原确认范围重试提取。"
        />

        {!missingExactRunId && read.isPending && !read.error ? <Skeleton paragraph={{ rows: 2 }} /> : null}

        {missingExactRunId ? (
          <Alert
            type="warning"
            showIcon
            title={`无法定位所选历史确认 ${expectedConfirmationId} 的运行记录`}
            description="服务端未返回该确认的精确历史运行标识（runId），已阻止读取最新记录或加载提取操作。请返回统一接口配置刷新后重试，或点击「复制为新候选」。"
          />
        ) : null}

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
              {read.isError && !notFound && !unauthorized && !missingExactRunId ? (
                <Button size="small" onClick={() => void read.refetch()}>重试读取</Button>
              ) : null}
              {history.pending?.state === 'unknown' && !missingExactRunId && !confirmationMismatch ? (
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
            title={`读取到的历史匹配记录与所选确认 ${expectedConfirmationId} 不一致`}
            description="为避免误展示或重试其他历史确认，已阻止加载该记录的提取状态与恢复操作。请返回统一接口配置刷新后重试，或点击「复制为新候选」。"
          />
        ) : null}

        {!missingExactRunId && !confirmationMismatch && !selectedRun && read.isSuccess ? (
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
