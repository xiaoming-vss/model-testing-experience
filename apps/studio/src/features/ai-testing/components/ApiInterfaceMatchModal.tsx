import { Alert, Button, Modal, Skeleton } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { ApiError } from '@/shared/api/request'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { matchErrorData, type ExtractionTarget, type MatchRun } from '../api/apiInterfaceMatch.api'
import { describeMatchError, matchErrorLabel, useApiInterfaceMatch } from '../hooks/useApiInterfaceMatch'
import { usePersonalLlmChoice } from '../hooks/usePersonalLlmChoice'
import { ApiMatchInterfacePicker, type MatchInterfacePicker } from './ApiMatchInterfacePicker'
import { ApiMatchScenarios } from './ApiMatchScenarios'
import { ApiMatchScope } from './ApiMatchScope'
import { matchActionsClass } from './apiMatchLayout'

const repositoryStatus = { complete: '已查询', empty: '目录为空', failed: '查询失败', binding_stale: '绑定已失效', limited: '超出检索上限' }
const runStatus = { queued: '等待匹配', running: '正在匹配接口', awaiting_confirmation: '匹配完成，待确认', confirmed: '已确认', failed: '匹配失败' }

export function ApiInterfaceMatchModal({
  projectId, requirementId, actorId, canWrite, busy, failureAttemptId, onClose, onManual, onOpenProfile, onOpenMaterial, onOpenExtraction,
}: {
  actorId?: string
  projectId: string
  requirementId: string
  canWrite: boolean
  busy: boolean
  failureAttemptId?: string
  onClose: () => void
  onManual?: () => void
  onOpenProfile?: () => void
  onOpenMaterial?: () => void
  onOpenExtraction?: (target: ExtractionTarget) => void
}) {
  const active = usePaneActive()
  const access = useProjectAccess(projectId)
  const match = useApiInterfaceMatch(requirementId, actorId, active)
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
  const unavailable = read.error instanceof ApiError && read.error.status === 404
  const unauthorized = read.error instanceof ApiError && (read.error.status === 401 || read.error.status === 403)
  const reason = matchErrorData(error)?.reason
  const editable = Boolean(run?.status === 'awaiting_confirmation' && access.can('write') && canWrite
    && !locked && !match.pending && !match.matchDisabled && match.ready
    && run.freshness !== 'superseded' && !run.invalidations.some(item => item.reason === 'source_stale'))
  const canExecute = access.can('execute')
  const canConfirm = canExecute && access.can('review')
  const canStart = canExecute && !match.matchDisabled && !match.pending && !locked && !running && match.ready
  const refreshRequired = Boolean(run?.freshness !== 'current' || match.refreshRequired)
  const openExtraction = onOpenExtraction
  function closePicker() {
    setPicker(undefined)
    requestAnimationFrame(() => pickerTrigger.current?.focus())
  }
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

  return <Modal open={active} centered width={800} title="接口匹配" onCancel={locked ? undefined : onClose}
    closable={!locked} keyboard={!locked} mask={{ closable: false }}
    footer={<div className="flex flex-wrap justify-end gap-2">
      {onManual ? <Button disabled={locked} onClick={onManual}>手动选择接口</Button> : null}
      <Button disabled={locked} onClick={onClose}>关闭</Button>
    </div>}>
    <div className="grid max-h-[63vh] min-w-0 gap-3 overflow-y-auto px-1 py-1" aria-busy={locked || read.isPending}>
      {read.isPending && !read.error ? <Skeleton paragraph={{ rows: 2 }} /> : null}
      {error || match.pending?.state === 'unknown' ? <div tabIndex={-1} ref={errorRef}>
        <Alert showIcon type={unavailable ? 'info' : 'warning'}
          title={unavailable ? '当前控制面尚未提供接口匹配，可使用手动选择接口。' : error ? describeMatchError(error) : '上次请求的结果暂未确认，请按原请求重试。'} />
        <div className={matchActionsClass}>
          {read.isError && !unavailable && !unauthorized ? <Button size="small" onClick={() => void read.refetch()}>重试读取</Button> : null}
          {match.pending?.state === 'unknown' ? <Button size="small" disabled={locked || !replayAllowed || read.isFetching || unauthorized}
            onClick={match.retryCommand}>重试上次请求</Button> : null}
          {guide ? <Button size="small" onClick={guide}>{reason === 'missing_material' ? '查看材料整理' : '查看仓库画像'}</Button> : null}
        </div>
      </div> : null}
      {selectedRun ? <div role="status">
        {runStatus[selectedRun.status]}{selectedRun.freshness !== 'current' ? ' · 来源需复核' : ''}
      </div> : null}
      {selectedRun?.repositories.length ? <details open={selectedRun.repositories.some(item => !['complete', 'empty'].includes(item.status))}>
        <summary>软件仓库检索范围（{selectedRun.repositories.length}）</summary>
        <ul className="m-0 pl-5 [overflow-wrap:anywhere]">
          {selectedRun.repositories.map((item, index) => <li key={item.softwareRepositoryId ?? index}>
            {item.name ?? '绑定仓库'} · {repositoryStatus[item.status]}
          </li>)}
        </ul>
      </details> : null}
      {selectedRun?.status === 'failed' ? <Alert showIcon type="warning" title={matchErrorLabel(selectedRun.failureReason) ?? '接口匹配未完成。'} /> : null}
      {!selectedRun && read.isSuccess ? <p className="m-0">从当前采用的材料整理和仓库画像匹配业务场景所需的接口。</p> : null}
      {selectedRun?.invalidations.filter(item => !item.actionId).map((item, index) =>
        <Alert key={index} type="warning" showIcon title={matchErrorLabel(item.reason) ?? '匹配来源需复核'}
          description={item.previousActionId ? `原动作 ${item.previousActionId}` : undefined} />)}
      {match.refreshRequired && selectedRun?.freshness === 'current' && !error
        ? <Alert showIcon type="warning" title="匹配目录已改变，请刷新匹配后确认。" /> : null}
      {selectedRun?.candidateId && !confirmed ? <>
        {selectedRun.coverageToken ? <Alert type="warning" showIcon title="软件仓库检索不完整，选入的场景需逐项复核。" /> : null}
        {selectedRun.scenarios.length ? <ApiMatchScenarios key={selectedRun.candidateId} draft={selectedRun} editable={editable} projectId={projectId}
          update={match.update} openPicker={value => {
            pickerTrigger.current = document.activeElement instanceof HTMLElement ? document.activeElement : null
            setPicker(value)
          }} /> : <Alert type="info" title={selectedRun.coverageToken ? '检索范围不完整，暂未返回可供匹配的场景。' : '材料中没有可供匹配的场景。'} />}
        {selectedRun.scenarios.length && canConfirm ? <ApiMatchScope draft={selectedRun}
          disabled={locked || busy || refreshRequired || !match.ready || Boolean(match.pending) || match.generationDisabled}
          onConfirm={scope => void withConnection(id => match.confirm(id, scope))} /> : null}
      </> : null}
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
        closePicker()
        if (editable) match.update({ changes: [{ actionId, selection }], repositoryReviews: [] })
      }} /> : null}
  </Modal>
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
