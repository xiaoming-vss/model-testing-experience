import { Alert, Button, Modal, Skeleton } from 'antd'
import { useEffect, useId, useLayoutEffect, useRef, useState } from 'react'
import { ApiError } from '@/shared/api/request'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { matchErrorData, type ExtractionTarget, type MatchDraftChange, type MatchRun } from '../api/apiInterfaceMatch.api'
import { describeMatchError, matchErrorLabel, useApiInterfaceMatch } from '../hooks/useApiInterfaceMatch'
import { usePersonalLlmChoice } from '../hooks/usePersonalLlmChoice'
import { describeMatchScope } from '../utils/apiMatchPresentation'
import { ApiMatchInterfacePicker, type MatchInterfacePicker } from './ApiMatchInterfacePicker'
import { ApiMatchScenarios } from './ApiMatchScenarios'
import { ApiMatchScope } from './ApiMatchScope'
import { matchActionsClass, matchPlainListClass, matchToolbarClass } from './apiMatchLayout'

const layout = {
  container: 'flex max-h-[calc(100dvh-64px)] flex-col p-4 max-narrow-sm:max-h-[calc(100dvh-24px)] max-narrow-sm:p-3',
  header: 'shrink-0',
  body: 'min-h-0 overflow-y-auto',
  footer: 'shrink-0',
}
const repositoryStatus = { complete: '已查询', empty: '目录为空', failed: '查询失败', binding_stale: '绑定已失效', limited: '超出检索上限' }
const runStatus = { queued: '等待匹配', running: '正在匹配接口', awaiting_confirmation: '匹配完成，待确认', confirmed: '已确认', failed: '匹配失败' }

export function ApiInterfaceMatchModal({
  projectId, requirementId, actorId, canWrite, busy, failureAttemptId, recoveryRunId, onClose, onManual, onOpenProfile, onOpenMaterial, onOpenExtraction,
}: {
  actorId?: string
  projectId: string
  requirementId: string
  canWrite: boolean
  busy: boolean
  failureAttemptId?: string
  recoveryRunId?: string
  onClose: () => void
  onManual?: () => void
  onOpenProfile?: () => void
  onOpenMaterial?: () => void
  onOpenExtraction?: (target: ExtractionTarget) => void
}) {
  const active = usePaneActive()
  const access = useProjectAccess(projectId)
  const match = useApiInterfaceMatch(requirementId, actorId, active, recoveryRunId)
  const llm = usePersonalLlmChoice(projectId)
  const [picker, setPicker] = useState<MatchInterfacePicker>()
  const pickerTrigger = useRef<HTMLElement>(null)
  const [choosing, setChoosing] = useState(false)
  const [choiceError, setChoiceError] = useState<unknown>()
  const { read, run, mutation } = match
  const error = read.error ?? choiceError ?? match.commandError ?? mutation.error
  const errorRef = useRef<HTMLDivElement>(null)
  const running = run?.status === 'queued' || run?.status === 'running'
  const locked = choosing || mutation.isPending || match.pending?.state === 'sending'
  const savingDraft = (match.pending?.state === 'sending' && match.pending.command.kind === 'update')
    || (mutation.isPending && mutation.variables?.command.kind === 'update')
  const unavailable = read.error instanceof ApiError && read.error.status === 404
  const unauthorized = read.error instanceof ApiError && (read.error.status === 401 || read.error.status === 403)
  const reason = matchErrorData(error)?.reason
  const editable = Boolean(run?.status === 'awaiting_confirmation' && access.can('write') && canWrite
    && !locked && !match.pending && !match.matchDisabled && match.ready
    && run.freshness !== 'superseded' && !run.invalidations.some(item => item.reason === 'source_stale'))
  const canExecute = access.can('execute')
  const canConfirm = canExecute && access.can('review')
  const canStart = !recoveryRunId && canExecute && !match.matchDisabled && !match.pending && !locked && !running && match.ready
  const refreshRequired = Boolean(run?.freshness !== 'current' || match.refreshRequired)
  const openExtraction = onOpenExtraction
  function closePicker() {
    const trigger = pickerTrigger.current
    setPicker(undefined)
    requestAnimationFrame(() => {
      if (document.activeElement === document.body) trigger?.focus()
    })
  }
  const updateDraft = useDraftFocus(match.update, {
    active, busy: locked || read.isFetching, failed: Boolean(error),
    revision: run?.candidateId ? run.draftRevision : undefined, pickerOpen: Boolean(picker),
  })
  useEffect(() => { if (error) errorRef.current?.focus() }, [error])
  useEffect(() => {
    if (active && mutation.data) openExtraction?.(mutation.data)
  }, [active, mutation.data, openExtraction])
  const withConnection = async (action: (connectionId: string) => void) => {
    setChoosing(true)
    setChoiceError(undefined)
    try {
      action(await llm.choose({ alwaysConfirm: true }))
    } catch (error) {
      if (!(error instanceof Error) || !['已取消操作', '页面已关闭'].includes(error.message)) setChoiceError(error)
    } finally {
      setChoosing(false)
    }
  }
  const guide = reason === 'missing_material' ? onOpenMaterial
    : ['missing_profile', 'profile_material_changed'].includes(reason ?? '') ? onOpenProfile : undefined
  const selectedRun = unauthorized || unavailable ? undefined : run
  const confirmed = selectedRun?.confirmation
  const target = confirmedTarget(confirmed, failureAttemptId)
  const pendingKind = match.pending?.command.kind
  const replayAllowed = pendingKind === 'update' ? canWrite && access.can('write') : pendingKind === 'confirm' ? canConfirm : canExecute
  const draft = selectedRun?.candidateId && !confirmed ? selectedRun : undefined
  const eligible = new Set(draft && !refreshRequired
    ? describeMatchScope(draft, draft.scenarios).validScenarios.map(scenario => scenario.scenarioId)
    : [])

  return <Modal open={active} centered width={1080} title={recoveryRunId ? '旧版接口匹配' : '接口匹配'} onCancel={locked ? undefined : onClose}
    closable={!locked} keyboard={!locked} mask={{ closable: false }}
    classNames={layout}
    footer={<div className="grid min-w-0 gap-2">
      {draft?.scenarios.length ? <ApiMatchScope draft={draft} eligible={eligible}
        disabled={!canConfirm || locked || busy || refreshRequired || !match.ready || Boolean(match.pending) || match.generationDisabled}
        onConfirm={canConfirm ? scope => void withConnection(id => match.confirm(id, scope)) : undefined} /> : null}
      <div className="flex flex-wrap justify-end gap-2">
        {onManual ? <Button disabled={locked} onClick={onManual}>手动选择接口</Button> : null}
        <Button disabled={locked} onClick={onClose}>关闭</Button>
      </div>
    </div>}>
    <div className="tp-surface grid min-w-0 gap-3 px-1 py-1 [overflow-wrap:anywhere]" aria-busy={locked || read.isPending}>
      {read.isPending && !read.error ? <Skeleton paragraph={{ rows: 2 }} /> : null}
      {error || match.pending?.state === 'unknown' ? <div tabIndex={-1} ref={errorRef}>
        <Alert showIcon type={unavailable ? 'info' : 'warning'}
          title={unavailable ? (recoveryRunId ? '此旧版匹配已不可恢复。' : '当前控制面尚未提供接口匹配，可使用手动选择接口。')
            : error ? describeMatchError(error) : '上次请求的结果暂未确认，请按原请求重试。'} />
        <div className={matchActionsClass}>
          {read.isError && !unavailable && !unauthorized ? <Button size="small" onClick={() => void read.refetch()}>重试读取</Button> : null}
          {match.pending?.state === 'unknown' ? <Button size="small" disabled={locked || !replayAllowed || read.isFetching || unauthorized}
            onClick={match.retryCommand}>重试上次请求</Button> : null}
          {guide ? <Button size="small" onClick={guide}>{reason === 'missing_material' ? '查看材料整理' : '查看仓库画像'}</Button> : null}
        </div>
      </div> : null}
      <div className={matchToolbarClass}>
        <div role="status" className={`${matchActionsClass} items-center`}>
          {selectedRun ? <span className="tp-tone-tag tone-blue">{runStatus[selectedRun.status]}</span> : null}
          {selectedRun && refreshRequired ? <span className="tp-tone-tag tone-amber">来源需复核</span> : null}
          {draft ? <strong>{eligible.size}/{draft.scenarios.length} 个场景可生成</strong> : null}
        </div>
        <span className="text-app-surface-text-muted">接口候选来自 MTX 接口库</span>
      </div>
      {selectedRun && (selectedRun.repositories.length > 0 || draft?.coverageToken)
        ? <RepositoryCoverage repositories={selectedRun.repositories} needsReview={Boolean(draft?.coverageToken)} />
        : null}
      {selectedRun?.status === 'failed' ? <Alert showIcon type="warning" title={matchErrorLabel(selectedRun.failureReason) ?? '接口匹配未完成。'} /> : null}
      {!selectedRun && read.isSuccess ? <p className="m-0">{recoveryRunId ? '此旧版匹配已不可恢复。' : '从当前采用的材料整理和仓库画像匹配业务场景所需的接口。'}</p> : null}
      {selectedRun?.invalidations.filter(item => !item.actionId).map((item, index) =>
        <Alert key={index} type="warning" showIcon title={matchErrorLabel(item.reason) ?? '匹配来源需复核'}
          description={item.previousActionId ? `原动作 ${item.previousActionId}` : undefined} />)}
      {match.refreshRequired && selectedRun?.freshness === 'current' && !error
        ? <Alert showIcon type="warning" title="匹配目录已改变，请刷新匹配后确认。" /> : null}
      {draft ? (draft.scenarios.length ? <ApiMatchScenarios key={draft.candidateId} draft={draft} eligible={eligible}
          editable={editable} savingDraft={savingDraft} projectId={projectId} update={updateDraft} openPicker={value => {
            pickerTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
            setPicker(value)
          }} /> : <Alert type="info" title={draft.coverageToken ? '检索范围不完整，暂未返回可供匹配的场景。' : '材料中没有可供匹配的场景。'} />)
        : null}
      {target ? <div className={matchActionsClass}>
        <Button disabled={locked} onClick={() => openExtraction?.({ attemptId: target.attemptId, confirmationId: target.confirmationId })}>查看接口配置提取</Button>
        {canExecute && target.failed && !refreshRequired && !match.generationDisabled ? <Button disabled={locked || !match.ready || Boolean(match.pending)}
          onClick={() => void withConnection(id => match.retryExtraction(id, target.attemptId))}>重试配置提取</Button> : null}
      </div> : null}
      {canStart && (selectedRun === null || selectedRun?.status === 'failed' || refreshRequired || confirmed) ? <div>
        <Button type="primary" onClick={() => void withConnection(id => match.start(id,
          selectedRun?.status === 'failed' && !refreshRequired ? 'match_failed' : selectedRun ? 'refresh_sources' : undefined,
        ))}>{selectedRun?.status === 'failed' && !refreshRequired ? '重试匹配' : selectedRun ? '刷新匹配' : '开始匹配'}</Button>
      </div> : null}
    </div>
    {active ? llm.dialog : null}
    {active && picker ? <ApiMatchInterfacePicker projectId={projectId} requirementId={requirementId} picker={picker}
      onClose={closePicker} onSelect={(actionId, selection) => {
        if (!editable) return closePicker()
        setPicker(undefined)
        updateDraft({ changes: [{ actionId, selection }], repositoryReviews: [] }, pickerTrigger.current)
      }} /> : null}
  </Modal>
}

function useDraftFocus(update: (change: MatchDraftChange) => void, { active, busy, failed, revision, pickerOpen }: {
  active: boolean
  busy: boolean
  failed: boolean
  revision?: number
  pickerOpen: boolean
}) {
  const origin = useRef<{ target: HTMLElement | null; list: HTMLElement }>(null)
  useEffect(() => {
    function trackFocus(event: FocusEvent) {
      const focus = origin.current
      const target = event.target
      if (!focus || target === document.body) return
      focus.target = target instanceof HTMLElement && focus.list.contains(target) ? target : null
    }
    document.addEventListener('focusin', trackFocus)
    return () => document.removeEventListener('focusin', trackFocus)
  }, [])
  useLayoutEffect(() => {
    if (active && (busy || pickerOpen)) return
    const focus = origin.current
    origin.current = null
    // A disabled or removed control can leave focus on the body while the draft reloads.
    if (!active || failed || !focus?.target || !focus.list.isConnected || document.activeElement !== document.body) return
    if (focus.target.isConnected && !focus.target.matches(':disabled') && !focus.target.closest('[hidden]')) {
      focus.target.focus()
    } else {
      focus.list.querySelector<HTMLButtonElement>('button[aria-pressed="true"]')?.focus()
    }
  }, [active, busy, failed, pickerOpen, revision])
  return (change: MatchDraftChange, trigger = document.activeElement) => {
    const list = trigger?.closest<HTMLElement>('[data-match-scenario-list]')
    origin.current = trigger instanceof HTMLElement && list ? { target: trigger, list } : null
    update(change)
  }
}

function RepositoryCoverage({ repositories, needsReview }: { repositories: MatchRun['repositories']; needsReview: boolean }) {
  const [open, setOpen] = useState(false)
  const id = useId()
  const reasons = (['limited', 'failed', 'binding_stale'] as const).flatMap(status => {
    const count = repositories.filter(item => item.status === status).length
    return count ? [`${count} 个仓库${repositoryStatus[status]}`] : []
  })
  const incomplete = needsReview || reasons.length > 0
  return <section aria-label="软件仓库检索范围" className="rounded-lg border border-app-surface-border px-3 py-2">
    <div className={matchToolbarClass}>
      {incomplete ? <div className={`${matchActionsClass} items-center`}>
        <strong className="tp-tone-tag tone-amber">检索范围不完整</strong>
        <span>{reasons.join('，') || '服务端未返回具体原因'}</span>
      </div> : <strong>软件仓库检索范围</strong>}
      <Button size="small" aria-expanded={open} aria-controls={id} onClick={() => setOpen(value => !value)}>
        {open ? '收起仓库状态' : `查看仓库状态（${repositories.length}）`}
      </Button>
    </div>
    <div id={id} hidden={!open} className="pt-2">
      {repositories.length ? <ul className={matchPlainListClass}>
        {repositories.map((item, index) => <li key={item.softwareRepositoryId ?? index}
          className="flex flex-wrap justify-between gap-2 border-t border-[var(--app-list-row-border)] py-2">
          <span>{item.name || item.softwareRepositoryId || '仓库名称未返回'}</span>
          <span className={`tp-tone-tag tone-${item.status === 'complete' ? 'green' : item.status === 'empty' ? 'slate' : 'amber'}`}>
            {repositoryStatus[item.status]}
          </span>
        </li>)}
      </ul> : <p className="my-2">服务端未返回仓库检索记录。</p>}
      {needsReview ? <p className="mb-0 mt-2 text-app-surface-text-muted">选入场景前需逐项复核仓库覆盖。</p> : null}
    </div>
  </section>
}

function confirmedTarget(confirmed: MatchRun['confirmation'], failureAttemptId?: string) {
  if (!confirmed) return
  const { confirmationId, extractionAttemptId, latestExtractionAttempt } = confirmed
  if (latestExtractionAttempt?.confirmationId === confirmationId) return {
    confirmationId, attemptId: latestExtractionAttempt.attemptId,
    failed: ['failed', 'error', 'canceled'].includes(latestExtractionAttempt.status),
  }
  return { confirmationId, attemptId: extractionAttemptId, failed: latestExtractionAttempt === undefined && failureAttemptId === extractionAttemptId }
}
