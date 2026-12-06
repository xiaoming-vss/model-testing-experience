import { ThunderboltOutlined } from '@ant-design/icons'
import { Alert, Button, Empty, Pagination, Spin, Table, Tag, type TableColumnsType } from 'antd'
import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { configLegacySource, interfaceConfigApi, INTERFACE_CONFIG_LABEL, type ConfigChanges, type ConfigExtractionTarget, type ConfigRunBase, type InterfaceConfigItem } from '../api/interfaceConfig.api'
import { configDetailKey, configErrorLabel, useInterfaceConfig } from '../hooks/useInterfaceConfig'
import { ApiInterfaceSelector } from './ApiInterfaceSelector'
import { AdoptedCard, RunningCandidateTile } from './CandidateProvenance'
import { CandidateStageActions } from './CandidateStageActions'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import chainStyles from '../styles/generation-chain.module.css'
import canvasStyles from '../styles/generation-canvas.module.css'
import candidateStyles from '../styles/candidate-workspace.module.css'
import configStyles from '../styles/interface-config-workspace.module.css'

type Props = {
  actorId?: string
  projectId: string
  requirementId: string
  open: boolean
  onClose: () => void
  chooseConnection: () => Promise<string>
  onOpenExtraction: (target: ConfigExtractionTarget) => void
  inspectorContainer?: HTMLElement | null
  inspectorActionContainer?: HTMLElement | null
}

type Continuation = { candidateId: string; currentToken: string; message?: string; attemptId?: string }

function useConfigWorkspace({ actorId, projectId, requirementId, open, chooseConnection, onOpenExtraction }: Props) {
  const client = useQueryClient()
  const { can } = useProjectAccess(projectId)
  const state = useInterfaceConfig(requirementId, actorId, open)
  const { current, candidate, candidateId, pending, running, submit } = state
  const [picking, setPicking] = useState(false)
  const [additions, setAdditions] = useState<string[]>([])
  const [choosing, setChoosing] = useState(false)
  const [localError, setLocalError] = useState<string>()
  const choiceOpen = useRef(false)
  const mounted = useRef(false)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  const continuationKey = ['interfaceConfigContinuation', actorId, requirementId]
  const savedContinuation = useQuery<Continuation | null>({
    queryKey: continuationKey, queryFn: () => null, enabled: false,
  }).data
  const slot = current.data
  const isCurrentView = !candidateId || slot?.candidateId === candidateId
  const seed = isCurrentView && !slot?.candidateId ? slot?.legacySeed : undefined
  const list = isCurrentView ? slot?.interfaceConfig ?? seed?.interfaceConfig : candidate.data?.interfaceConfig
  const shownId = isCurrentView ? slot?.candidateId : candidateId
  const selected = candidate.data
  const canWrite = Boolean(slot?.capabilities?.unifiedEnabled) && can('write')
  const canGenerate = Boolean(slot?.capabilities?.unifiedEnabled && slot.capabilities.matchEnabled) && can('execute')
  const canReview = Boolean(slot?.capabilities?.unifiedEnabled) && can('review')
  const editable = !isCurrentView && selected?.editable && selected.disposition === 'available'
  const busy = Boolean(pending || choosing)
  const canChange = canWrite && (isCurrentView || Boolean(selected?.disposition === 'available'))
  const canAdopt = canReview && !isCurrentView && selected?.disposition === 'available' &&
    Boolean(list?.items.length && list.items.every(item => item.availability === 'available'))
  const continuation = isCurrentView && savedContinuation?.candidateId === slot?.candidateId ? savedContinuation : null
  const base: ConfigRunBase | undefined = !isCurrentView
    ? selected?.currentAttemptId ? { kind: 'candidate', candidateId: selected.candidateId, expectedAttemptId: selected.currentAttemptId, expectedCandidateToken: selected.candidateToken } : undefined
    : slot?.candidateId ? { kind: 'current', expectedCurrentToken: slot.currentToken }
      : seed ? { kind: 'legacy', legacySource: configLegacySource(seed) } : undefined

  function openExtraction(result: Continuation) {
    if (mounted.current && result.attemptId) onOpenExtraction({
      attemptId: result.attemptId, confirmationId: null, configCandidateId: result.candidateId, currentToken: result.currentToken,
    })
  }

  function cancelPicking() {
    setPicking(false)
    setAdditions([])
  }

  function selectVersion(id?: string) {
    if (busy || picking) return
    setLocalError(undefined)
    state.setCandidateId(id)
  }

  async function withConnection(action: (id: string) => Promise<void>) {
    if (choiceOpen.current) return
    choiceOpen.current = true
    setChoosing(true)
    setLocalError(undefined)
    try {
      await action(await chooseConnection())
    } catch (reason) {
      const message = configErrorLabel(reason)
      if (!['已取消操作', '已取消上一次操作', '页面已关闭'].includes(message)) setLocalError(message)
    } finally {
      choiceOpen.current = false
      setChoosing(false)
    }
  }

  function generate(retryAttemptId?: string) {
    if (!canGenerate || busy || running || (candidateId && !isCurrentView && !base)) return
    void withConnection(async connectionId => {
      await submit({ kind: 'run', body: retryAttemptId ? { connectionId, retryAttemptId } : { connectionId, base } })
    })
  }

  async function save(changes: ConfigChanges) {
    if (!canChange || busy) return
    setLocalError(undefined)
    if (!shownId) {
      if (await submit({ kind: 'create', body: { ...changes, legacySource: seed ? configLegacySource(seed) : undefined } })) cancelPicking()
      return
    }
    try {
      const source = isCurrentView
        ? await client.fetchQuery({
            queryKey: configDetailKey(requirementId, shownId),
            queryFn: () => interfaceConfigApi.detail(requirementId, shownId),
          })
        : selected
      if (!source?.currentAttemptId) { setLocalError('无法读取版本，请刷新后重试。'); return }
      const receipt = await submit({
        kind: editable ? 'edit' : 'derive', id: source.candidateId,
        body: { ...changes, expectedAttemptId: source.currentAttemptId, expectedCandidateToken: source.candidateToken },
      })
      if (receipt) cancelPicking()
    } catch (reason) { setLocalError(configErrorLabel(reason)) }
  }

  function showAdoption(result: Continuation) {
    client.setQueryData(continuationKey, result)
    openExtraction(result)
  }

  async function adopt(continueAfter?: boolean) {
    if (!canAdopt || !slot || !selected?.currentAttemptId || busy) return
    const identity = {
      action: 'adopt' as const, candidateId: selected.candidateId, expectedCurrentToken: slot.currentToken,
      expectedCandidateToken: selected.candidateToken, expectedAttemptId: selected.currentAttemptId,
    }
    async function commit(connectionId?: string) {
      setLocalError(undefined)
      const receipt = await submit({ kind: 'adopt', body: connectionId ? { ...identity, continueAfter: true, connectionId } : identity })
      if (receipt?.kind === 'adopt') showAdoption({
        candidateId: receipt.candidateId, currentToken: receipt.contentToken,
        message: receipt.continuationError, attemptId: receipt.continuationAttemptId ?? undefined,
      })
    }
    if (continueAfter) await withConnection(commit)
    else await commit()
  }

  async function retryExtraction(connectionId: string) {
    if (!continuation) return
    const receipt = await submit({ kind: 'continueExtraction', body: { connectionId, currentToken: continuation.currentToken } })
    if (receipt?.kind === 'continueExtraction') showAdoption({ ...continuation, message: undefined, attemptId: receipt.attemptId })
  }

  async function replay() {
    const receipt = await state.replay()
    if (receipt?.kind === 'adopt') showAdoption({
      candidateId: receipt.candidateId, currentToken: receipt.contentToken,
      message: receipt.continuationError, attemptId: receipt.continuationAttemptId ?? undefined,
    })
    if (receipt?.kind === 'continueExtraction' && continuation) showAdoption({ ...continuation, message: undefined, attemptId: receipt.attemptId })
    if (receipt?.kind === 'create' || receipt?.kind === 'edit' || receipt?.kind === 'derive') cancelPicking()
  }

  const readError = current.error ?? (!isCurrentView ? candidate.error : null)
  return { state, slot, isCurrentView, seed, list, shownId, selected, can, canChange, canGenerate, canReview, canAdopt,
    editable, busy, continuation, picking, setPicking, additions, setAdditions, localError, setLocalError, base, readError,
    openExtraction, cancelPicking, selectVersion, withConnection, generate, save, adopt, retryExtraction, replay }
}

export function InterfaceConfigWorkspace(props: Props) {
  const { projectId, requirementId, open, onClose, inspectorContainer, inspectorActionContainer } = props
  const { state, slot, isCurrentView, seed, list, shownId, selected, can, canChange, canGenerate, canReview, canAdopt,
    editable, busy, continuation, picking, setPicking, additions, setAdditions, localError, setLocalError, base, readError,
    openExtraction, cancelPicking, selectVersion, withConnection, generate, save, adopt, retryExtraction, replay } = useConfigWorkspace(props)
  const { current, candidate, candidates, candidateId, latest, attempt, pending, error, running } = state
  const others = candidates.data?.items.filter(item => item.candidateId !== slot?.candidateId && item.candidateId !== candidateId) ?? []
  const latestCandidate = attempt?.status === 'succeeded' ? attempt.candidateId : undefined
  const hasLatestTile = latestCandidate && !others.some(item => item.candidateId === latestCandidate) &&
    latestCandidate !== slot?.candidateId && latestCandidate !== candidateId
  const footer = <section className={candidateStyles.scope} aria-label="阶段操作">
    <div className="gc-candidate-dock">
      {pending?.uncertain ? <Alert type="warning" showIcon title="上次请求的结果尚未确认"
        action={<Button size="small" onClick={() => void replay()}>重试上次请求</Button>} /> : null}
      {!pending?.uncertain && (localError || error) ? <Alert type="error" showIcon title={localError ?? error?.message}
        action={!busy && error?.command.kind === 'edit' && error.command.id === shownId && error.command.body.removeInterfaceIds?.length
          ? <Button size="small" onClick={() => void save({ removeInterfaceIds: error.command.kind === 'edit' ? error.command.body.removeInterfaceIds : undefined })}>重试移除</Button> : undefined} /> : null}
      {attempt?.status === 'failed' || attempt?.status === 'empty' ? <Alert type={attempt.status === 'empty' ? 'info' : 'warning'} showIcon
        title={attempt.status === 'empty' ? '未匹配到可加入的接口' : attempt.errorMessage || '自动匹配未完成'}
        action={canGenerate ? <Button size="small" autoInsertSpace={false} disabled={busy || running} onClick={() => generate(attempt.attemptId)}>重试</Button> : undefined} /> : null}
      {attempt?.status === 'succeeded' && attempt.warnings?.length ? <Alert type="info" showIcon
        title="部分仓库或接口暂未纳入匹配，请检查候选清单。" /> : null}
      {picking ? <div className="gc-candidate-secondary-row">
        <Button onClick={cancelPicking} disabled={busy}>取消</Button>
        <Button type="primary" disabled={!additions.length || busy} onClick={() => void save({ addInterfaceIds: additions })}>加入清单</Button>
      </div> : <>
        {canGenerate ? <div className="gc-candidate-gen-head">
          <span className="gc-candidate-gen-icon"><ThunderboltOutlined aria-hidden /></span>
          <div className="gc-candidate-gen-copy"><strong>生成新版本</strong><span>自动匹配接口</span></div>
          <Button type={isCurrentView ? 'primary' : 'default'} loading={running}
            disabled={busy || Boolean(readError) || (!isCurrentView && !base)} onClick={() => generate()}>开始生成</Button>
        </div> : null}
        {canChange && !readError ? <Button disabled={busy} onClick={() => { setLocalError(undefined); setPicking(true) }}>从接口库添加</Button> : null}
        {canChange && !editable && list?.items.length ? <Button disabled={busy} onClick={() => void save({})}>编辑为新候选</Button> : null}
        {selected && !isCurrentView && canReview && selected.disposition === 'available' ? <>
          {canAdopt ? <CandidateStageActions candidate={selected} continueLabel="采用并生成下一阶段"
            canAdopt canContinue={can('execute')} canEdit={false} canRevise={false} canDispose={false}
            loading={busy} editing={false} revisionOpen={false} revisionDirty={false} currentActive={running}
            onAdopt={value => void adopt(value)} onEdit={() => undefined} onSave={() => undefined} onCancelEdit={() => undefined}
            onRevise={() => undefined} onDispose={() => undefined} />
            : <Button type="primary" disabled>采用</Button>}
        </> : null}
        {continuation?.message && can('execute') && slot?.capabilities?.unifiedEnabled
          ? <Button disabled={busy} onClick={() => void withConnection(retryExtraction)}>重试提取</Button> : null}
        {continuation?.attemptId ? <Button onClick={() => openExtraction(continuation)}>查看本次提取</Button> : null}
      </>}
    </div>
  </section>

  return <>
    <GenerationArtifactFrame open={open} hideHeader={Boolean(inspectorContainer)} title={INTERFACE_CONFIG_LABEL} onCancel={onClose}
      className={`${chainStyles.scope} ${canvasStyles.scope} ${configStyles.compact} generation-chain-modal`}>
      <div className="min-w-0 space-y-3 overflow-auto p-4">
        {continuation ? <Alert showIcon type={continuation.message ? 'warning' : 'success'}
          title={continuation.attemptId ? '已采用，已排队提取' : continuation.message ? '已采用，配置提取未启动' : '已采用'}
          description={continuation.message} /> : null}
        {readError ? <Alert type="error" showIcon title={configErrorLabel(readError)}
          action={<Button onClick={() => void (current.error ? current.refetch() : candidate.refetch())}>重试读取</Button>} />
          : current.isPending || (!isCurrentView && candidate.isPending) ? <Spin />
            : picking ? <section aria-label="从接口库添加" className="space-y-2">
              <h3 className="text-sm font-semibold">从接口库添加</h3>
              <ApiInterfaceSelector projectId={projectId} requirementId={requirementId} disabled={busy}
                excludedInterfaceIds={list?.interfaceIds} value={additions} onChange={setAdditions} />
            </section> : <InterfaceConfigList items={list?.items ?? []} edit={canChange && Boolean(editable)} busy={busy}
              onRemove={id => void save({ removeInterfaceIds: [id] })} />}
      </div>
      {!inspectorActionContainer && footer}
    </GenerationArtifactFrame>
    {open && inspectorContainer && createPortal(<div className={candidateStyles.scope}>
      <section className="gc-candidate-focus" aria-label="当前查看">
        <div className="gc-candidate-focus-head">
          <span className={`gc-candidate-focus-kind${isCurrentView && slot?.candidateId ? ' is-current' : ''}`}>
            <span aria-hidden />{seed ? '历史选择' : isCurrentView ? '当前采用' : '候选'}
          </span>
          <strong className="gc-candidate-focus-id">{shownId?.slice(0, 8) ?? (seed ? '历史配置' : '尚未采用')}</strong>
        </div>
        {list && <div className="gc-candidate-stats"><span><b>{list.interfaceIds.length}</b> 个接口</span></div>}
      </section>
      {!isCurrentView ? <AdoptedCard current={slot} selectedIsCurrent={false} onSelect={() => selectVersion()} /> : null}
      <section className="gc-candidate-candidates" aria-label="候选版本">
        <div className="gc-candidate-section-head"><h3>其他候选</h3><span>{Math.max(0,
          (candidates.data?.total ?? 0) - Number(Boolean(slot?.candidateId)) - Number(!isCurrentView)) + Number(running)} 个</span></div>
        {latest.error || candidates.error ? <Alert type="error" title="候选或运行记录读取失败"
          action={<Button onClick={() => { void latest.refetch(); void candidates.refetch() }}>重试读取</Button>} /> : null}
        <div className="gc-candidate-grid">
          {running && <RunningCandidateTile />}
          {others.map(item => <button type="button" className="gc-candidate-tile" key={item.candidateId} disabled={busy || picking}
            onClick={() => selectVersion(item.candidateId)}>
            <span className="gc-candidate-tile-name">候选 {item.candidateId.slice(0, 8)}</span>
            <span className="gc-candidate-tile-meta">{item.interfaceCount} 个接口{item.disposition === 'rejected' ? ' · 已拒绝' : ''}</span>
          </button>)}
          {hasLatestTile && <Button size="small" disabled={busy || picking} onClick={() => selectVersion(latestCandidate)}>查看本次候选</Button>}
        </div>
        {!running && !others.length && !hasLatestTile && !candidates.isPending ? <p className="gc-candidate-empty">暂无其他候选</p> : null}
        {(candidates.data?.total ?? 0) > state.pageSize ? <Pagination size="small" current={state.page} pageSize={state.pageSize}
          onChange={state.setPage} total={candidates.data?.total} showSizeChanger={false} /> : null}
      </section>
    </div>, inspectorContainer)}
    {open && inspectorActionContainer && createPortal(footer, inspectorActionContainer)}
  </>
}

function InterfaceConfigList({ items, edit, busy, onRemove }: {
  items: InterfaceConfigItem[]; edit: boolean; busy: boolean; onRemove: (id: string) => void
}) {
  const columns: TableColumnsType<InterfaceConfigItem> = [
    { title: '接口', key: 'interface', render: (_, item) => <div className="[overflow-wrap:anywhere]">
      <div className="font-semibold">{item.name || '不可用接口'}</div>
      <code className="text-xs">{[item.method, item.fullPath || item.path || item.interfaceId].filter(Boolean).join(' ')}</code>
      {item.softwareRepositoryName && <div className="text-xs text-app-surface-text-muted">{item.softwareRepositoryName}</div>}
      {item.availability === 'unavailable' && <Tag color="warning">已不可用</Tag>}
    </div> },
    { title: '来源', key: 'source', width: 94, render: (_, item) => <Tag>{item.source === 'manual' ? '手动添加' : '自动匹配'}</Tag> },
  ]
  if (edit) columns.push({ title: '操作', key: 'actions', width: 68, render: (_, item) =>
    <Button type="link" size="small" disabled={busy} aria-label={`移除 ${item.name ?? item.interfaceId}`}
      onClick={() => onRemove(item.interfaceId)}>移除</Button> })
  return <>
    <h3 className="mb-3 text-sm font-semibold">接口清单</h3>
    {!items.length ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚无接口，可自动匹配或从接口库添加。" />
      : <Table className="tp-list-table" aria-label="接口清单" size="small" tableLayout="fixed"
        columns={columns} dataSource={items} rowKey="interfaceId" pagination={false} />}
  </>
}
