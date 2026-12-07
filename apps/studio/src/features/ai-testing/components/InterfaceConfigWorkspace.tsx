import { ThunderboltOutlined } from '@ant-design/icons'
import { Alert, Button, Empty, Pagination, Spin, Table, Tag, type TableColumnsType } from 'antd'
import { useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ApiError } from '@/shared/api/request'
import { INTERFACE_CONFIG_LABEL, type InterfaceConfigCandidate, type InterfaceConfigCurrent, type InterfaceConfigItem } from '../api/interfaceConfig.api'
import type { DependencyGraph } from '../api/apiDependency.contract'
import { configErrorLabel, useConfigCandidate } from '../hooks/useInterfaceConfig'
import { configSaveSource, useConfigWorkspace, type ConfigSaveSource, type InterfaceConfigWorkspaceProps } from '../hooks/useConfigWorkspace'
import { useInterfaceSelectionGuard } from '../hooks/useInterfaceSelectionGuard'
import { fieldDraftWarning, useDependencyFieldDraft } from '../hooks/useDependencyFieldDraft'
import { useScenarioCurrentConflict } from '../hooks/useScenarioCurrentGuard'
import { ApiInterfaceSelector } from './ApiInterfaceSelector'
import { ApiDependencyWorkspace } from './ApiDependencyWorkspace'
import { AdoptedCard, RunningCandidateTile } from './CandidateProvenance'
import { CandidateStageActions } from './CandidateStageActions'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import chainStyles from '../styles/generation-chain.module.css'
import canvasStyles from '../styles/generation-canvas.module.css'
import candidateStyles from '../styles/candidate-workspace.module.css'
import configStyles from '../styles/interface-config-workspace.module.css'

const emptyGraph: DependencyGraph = { schemaVersion: 'api_dependency_graph/1.0', scenarios: [] }

function adoptionSource(isCurrent: boolean, shownId?: string | null, current?: InterfaceConfigCurrent, candidate?: InterfaceConfigCandidate) {
  if (isCurrent) return current?.candidateId ? { candidateId: current.candidateId, contentToken: current.currentToken } : undefined
  const adopted = candidate?.adoptedSource
  return shownId && adopted?.candidateId === shownId && candidate?.candidateId === shownId && typeof adopted.contentToken === 'string' &&
    adopted.contentToken.trim() ? adopted : undefined
}

function usePickerFocus(picking: boolean) {
  const pickerTrigger = useRef<HTMLButtonElement | HTMLAnchorElement>(null)
  const restorePickerFocus = useRef(false)
  useLayoutEffect(() => {
    if (!picking && restorePickerFocus.current) {
      restorePickerFocus.current = false
      pickerTrigger.current?.focus()
    }
  }, [picking])
  return { pickerTrigger, rememberPickerFocus: () => { restorePickerFocus.current = true } }
}

type GraphView = Pick<ReturnType<typeof useConfigWorkspace>,
  'slot' | 'isCurrentView' | 'list' | 'shownId' | 'selected' | 'canChange'>

function useDependencyGraphView(requirementId: string, open: boolean, { slot, isCurrentView, list, shownId, selected, canChange }: GraphView) {
  const [draft, setDraft] = useState<{ version: string; graph: DependencyGraph; source?: ConfigSaveSource }>()
  const [view, setView] = useState<{ version: string; graph: boolean }>()
  const adopted = adoptionSource(isCurrentView, shownId, slot, selected)
  const viewVersion = JSON.stringify([requirementId, shownId, adopted?.contentToken, isCurrentView, isCurrentView ? null : selected?.candidateToken])
  const hasGraph = Boolean(list?.graph)
  const graphEnabled = slot?.capabilities?.dependencyGraphEnabled === true
  const graph = draft?.graph ?? list?.graph ?? emptyGraph
  const graphShown = Boolean(draft || (view?.version === viewVersion ? view.graph && (hasGraph || graphEnabled) : hasGraph))
  const currentDetail = useConfigCandidate(requirementId, isCurrentView ? shownId ?? undefined : undefined, open && graphShown && canChange && graphEnabled)
  const sourceDetail = isCurrentView ? currentDetail.data : selected
  const source = sourceDetail?.candidateId === shownId ? configSaveSource(sourceDetail) : undefined
  const version = JSON.stringify([viewVersion, source?.expectedCandidateToken, source?.expectedAttemptId])
  const stale = Boolean(draft && draft.version !== version)
  const fields = useDependencyFieldDraft({ version, graph, items: list?.items ?? [], validation: list?.validation })
  const showDependencyGraph = graphShown || fields.conflict
  const canEditGraph = canChange && graphEnabled && (!shownId || Boolean(source) && !currentDetail.isError)
  function changeGraph(nextGraph: DependencyGraph) {
    if (fields.conflict || stale || !canEditGraph) return
    setDraft(previous => ({ version, source: previous?.source ?? source, graph: nextGraph }))
  }
  return { draft, setDraft, fields, hasGraph, graphEnabled, showDependencyGraph, currentDetail, canEditGraph, stale, adopted,
    toggleGraph: () => setView({ version: viewVersion, graph: !showDependencyGraph }), changeGraph }
}

function ConfigReadNotice({ requirementId, queries: { current, candidate, adoption }, awaiting, error, isCurrent }: {
  requirementId: string
  queries: ReturnType<typeof useConfigWorkspace>['state']
  awaiting: boolean; error: unknown; isCurrent: boolean
}) {
  const conflict = useScenarioCurrentConflict(requirementId)
  if (awaiting) return <Alert type={current.error ? 'warning' : 'info'} showIcon
    title={current.isFetching ? '已采用，正在同步当前版本' : '当前采用版本尚未同步'}
    description={current.error ? configErrorLabel(current.error) : undefined}
    action={<Button loading={current.isFetching} onClick={() => void adoption.retry()}>重试读取当前版本</Button>} />
  if (isCurrent && conflict) return <Alert type="warning" showIcon title="当前采用版本已更新，请重新打开场景预览。"
    description={current.error ? configErrorLabel(current.error) : undefined}
    action={<Button loading={current.isFetching} onClick={() => void current.refetch()}>重试读取当前版本</Button>} />
  return error ? <Alert type="error" showIcon title={configErrorLabel(error)}
    action={<Button onClick={() => void (isCurrent ? current.refetch() : candidate.refetch())}>重试读取</Button>} /> : null
}

export function InterfaceConfigWorkspace(props: InterfaceConfigWorkspaceProps) {
  const { projectId, requirementId, open, onClose, inspectorContainer, inspectorActionContainer } = props
  const workspace = useConfigWorkspace(props)
  const { state, slot, currentId, awaitingCurrent, isCurrentView, seed, list, shownId, selected, can, canChange, canGenerate, canReview, canAdopt,
    editable, busy, selectionBusy, continuation, recovery, picking, setPicking, additions, setAdditions, localError, setLocalError, base, readError,
    openExtraction, cancelPicking, selectVersion, withConnection, generate, save, adopt, retryExtraction, replay } = workspace
  const { current, candidate, candidates, candidateId, latest, exact, attempt, result, pending, error, running } = state
  const { draft, setDraft, fields, hasGraph, graphEnabled, showDependencyGraph, currentDetail, canEditGraph, stale, adopted,
    toggleGraph, changeGraph } = useDependencyGraphView(requirementId, open, workspace)
  const editing = Boolean(draft) || fields.dirty || fields.conflict
  const validation = error && (error.command.kind === 'edit' || error.command.kind === 'derive' || error.command.kind === 'create') &&
    error.command.body.graph === draft?.graph ? error.validation : undefined
  const { pickerTrigger, rememberPickerFocus } = usePickerFocus(picking)
  useInterfaceSelectionGuard(open && (editing || picking && additions.length > 0),
    draft ? '接口配置有未保存的修改，确定放弃并离开吗？' : fields.dirty ? fieldDraftWarning : undefined)
  async function saveGraph() {
    if (!draft || fields.dirty || fields.conflict || stale || busy || running || !canEditGraph) return
    const addInterfaceIds = [...new Set(draft.graph.scenarios.flatMap(item => item.steps.map(step => step.interfaceId)))]
    if (await save({ graph: draft.graph, addInterfaceIds }, draft.source)) setDraft(undefined)
  }
  function close() {
    if (draft ? !window.confirm('接口配置有未保存的修改，确定放弃并离开吗？') : !fields.leave()) return
    fields.discard()
    setDraft(undefined)
    onClose()
  }
  const others = candidates.data?.items.filter(item => item.candidateId !== currentId && item.candidateId !== candidateId) ?? []
  const latestCandidate = result?.status === 'succeeded' ? result.candidateId : undefined
  const hasLatestTile = latestCandidate && !others.some(item => item.candidateId === latestCandidate) &&
    latestCandidate !== currentId && latestCandidate !== candidateId
  const footer = <section className={candidateStyles.scope} aria-label="阶段操作">
    <div className="gc-candidate-dock">
      {pending?.uncertain ? <Alert type="warning" showIcon title="上次请求的结果尚未确认"
        action={<Button size="small" disabled={pending.command.kind === 'continueExtraction' && !can('execute')}
          onClick={() => void replay().then(receipt => {
            if (receipt && (receipt.kind === 'create' || receipt.kind === 'edit' || receipt.kind === 'derive') && 'graph' in pending.command.body) setDraft(undefined)
          })}>重试上次请求</Button>} /> : null}
      {!pending?.uncertain && (localError || error) ? <Alert type="error" showIcon title={localError ?? error?.message}
        action={!busy && error?.command.kind === 'edit' && error.command.id === shownId && error.command.body.removeInterfaceIds?.length
          ? <Button size="small" onClick={() => void save({ removeInterfaceIds: error.command.kind === 'edit' ? error.command.body.removeInterfaceIds : undefined })}>重试移除</Button> : undefined} /> : null}
      {attempt?.status === 'failed' || attempt?.status === 'empty' ? <Alert type={attempt.status === 'empty' ? 'info' : 'warning'} showIcon
        title={attempt.status === 'empty' ? '未匹配到可加入的接口' : attempt.errorMessage || '自动匹配未完成'}
        description={attempt.warnings?.length ? '部分仓库或接口未能纳入匹配，仍可核对清单并从接口库补选。' : undefined}
          action={canGenerate ? <Button size="small" autoInsertSpace={false} disabled={busy || running || editing} onClick={() => generate(attempt.attemptId)}>重试</Button> : undefined} /> : null}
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
            disabled={busy || editing || Boolean(readError) || (!isCurrentView && !base)} onClick={() => generate()}>开始生成</Button>
        </div> : null}
        {canChange && !readError && !showDependencyGraph ? <Button ref={pickerTrigger} disabled={busy} onClick={() => {
          rememberPickerFocus(); setLocalError(undefined); setPicking(true)
        }}>从接口库添加</Button> : null}
        {selected && !isCurrentView && canReview && selected.disposition === 'available' ? <>
          {canAdopt && !editing ? <CandidateStageActions candidate={selected} continueLabel="采用并生成下一阶段"
            canAdopt canContinue={can('execute')} canEdit={false} canRevise={false} canDispose={false}
            loading={busy} editing={false} revisionOpen={false} revisionDirty={false} currentActive={running}
            onAdopt={value => void adopt(value)} onEdit={() => undefined} onSave={() => undefined} onCancelEdit={() => undefined}
            onRevise={() => undefined} onDispose={() => undefined} />
            : <Button type="primary" autoInsertSpace={false} disabled>采用</Button>}
        </> : null}
        {continuation && !continuation.attemptId && (continuation.errorCode || continuation.errorMessage) && can('execute') && !readError
          ? <Button disabled={busy || editing} onClick={() => void withConnection(retryExtraction)}>重试提取</Button> : null}
        {continuation?.attemptId ? <Button onClick={() => { if (fields.leave()) openExtraction(continuation) }}>查看本次提取</Button> : null}
      </>}
    </div>
  </section>

  return <>
    <GenerationArtifactFrame open={open} hideHeader={Boolean(inspectorContainer)} title={INTERFACE_CONFIG_LABEL} onCancel={close}
      className={`${chainStyles.scope} ${canvasStyles.scope} ${configStyles.compact} generation-chain-modal`}>
      <div className="min-w-0 space-y-3 overflow-auto p-4">
        {continuation ? <Alert showIcon type={continuation.errorCode || continuation.errorMessage ? 'warning' : 'success'}
          title={continuation.attemptId ? '已采用，可查看本次提取' : continuation.errorMessage || continuation.errorCode ? '已采用，配置提取未启动' : '已采用'}
          description={continuation.errorMessage} /> : null}
        {isCurrentView && recovery.isError && !continuation && !(recovery.error instanceof ApiError && recovery.error.status === 404) ?
          <Alert showIcon type="warning" title="配置提取记录读取失败" action={<Button onClick={() => void recovery.refetch()}>重试读取</Button>} /> : null}
        <ConfigReadNotice requirementId={requirementId} queries={state} awaiting={awaitingCurrent} error={readError} isCurrent={isCurrentView} />
        {!fields.active && (awaitingCurrent || readError) ? null : !fields.active && (current.isPending || (!isCurrentView && candidate.isPending)) ? <Spin />
            : picking ? <section aria-label="从接口库添加" className="space-y-2">
              <h3 className="text-sm font-semibold">从接口库添加</h3>
              <ApiInterfaceSelector autoFocus projectId={projectId} requirementId={requirementId} disabled={busy}
                excludedInterfaceIds={list?.interfaceIds} value={additions} onChange={setAdditions} />
            </section> : <>
              {(hasGraph || graphEnabled && canChange || draft || fields.conflict) &&
                <Button size="small" disabled={Boolean(draft) || busy || fields.conflict} onClick={() => {
                  if (fields.leave()) toggleGraph()
                }}>
                  {showDependencyGraph ? '查看接口清单' : hasGraph ? '查看依赖图' : '配置场景依赖'}
                </Button>}
              {showDependencyGraph ? <>
                {currentDetail.isError && !fields.conflict && canChange && graphEnabled && <Alert type="warning" showIcon
                  title="读取依赖图编辑版本失败" action={<Button onClick={() => void currentDetail.refetch()}>重试读取</Button>} />}
                <ApiDependencyWorkspace projectId={projectId} requirementId={requirementId} items={fields.scope.items}
                  graph={fields.scope.graph} validation={fields.scope.validation} unsavedValidation={validation}
                  adopted={adopted} currentSource={isCurrentView} fieldDirty={fields.dirty} editor={fields.editor} leaveFields={fields.leave} onDiscardFields={fields.discard}
                  canImport={can('write')} editable={canChange && graphEnabled} dirty={Boolean(draft)} stale={stale}
                  busy={busy || running} blocked={Boolean(readError) || !canEditGraph}
                  onChange={changeGraph}
                  onSave={() => void saveGraph()} onDiscard={() => setDraft(undefined)} />
              </>
                : <InterfaceConfigList items={list?.items ?? []} edit={canChange && Boolean(editable)} busy={busy}
                  onRemove={id => void save({ removeInterfaceIds: [id] })} />}
            </>}
      </div>
      {!inspectorActionContainer && footer}
    </GenerationArtifactFrame>
    {open && inspectorContainer && createPortal(<div className={candidateStyles.scope}>
      <section className="gc-candidate-focus" aria-label="当前查看">
        <div className="gc-candidate-focus-head">
          <span className={`gc-candidate-focus-kind${isCurrentView && currentId ? ' is-current' : ''}`}>
            <span aria-hidden />{seed ? '历史选择' : isCurrentView ? '当前采用' : '候选'}
          </span>
          <strong className="gc-candidate-focus-id">{shownId?.slice(0, 8) ?? (seed ? '历史配置' : '尚未采用')}</strong>
        </div>
        {list && <div className="gc-candidate-stats"><span><b>{list.interfaceIds.length}</b> 个接口</span></div>}
      </section>
      {!isCurrentView ? <AdoptedCard current={slot ?? { candidateId: currentId ?? null, active: false, invalidatedAt: null }}
        selectedIsCurrent={false} disabled={selectionBusy || picking || Boolean(draft)}
        onSelect={() => { if (fields.leave()) selectVersion() }} /> : null}
      <section className="gc-candidate-candidates" aria-label="候选版本">
        <div className="gc-candidate-section-head"><h3>其他候选</h3><span>{Math.max(0,
          (candidates.data?.total ?? 0) - Number(Boolean(currentId)) - Number(!isCurrentView)) + Number(running)} 个</span></div>
        {latest.error || exact.error || candidates.error ? <Alert type="error" title="候选或运行记录读取失败"
          action={<Button onClick={() => { void latest.refetch(); if (exact.error) void exact.refetch(); void candidates.refetch() }}>重试读取</Button>} /> : null}
        <div className="gc-candidate-grid">
          {running && <RunningCandidateTile />}
          {others.map(item => <button type="button" className="gc-candidate-tile" key={item.candidateId} disabled={selectionBusy || picking || Boolean(draft)}
            onClick={() => { if (fields.leave()) selectVersion(item.candidateId) }}>
            <span className="gc-candidate-tile-name">候选 {item.candidateId.slice(0, 8)}</span>
            <span className="gc-candidate-tile-meta">{item.interfaceCount} 个接口{item.disposition === 'rejected' ? ' · 已拒绝' : ''}</span>
          </button>)}
          {hasLatestTile && <Button size="small" disabled={selectionBusy || picking || Boolean(draft)}
            onClick={() => { if (fields.leave()) selectVersion(latestCandidate) }}>查看本次候选</Button>}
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
