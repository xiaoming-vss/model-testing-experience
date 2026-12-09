import { SaveOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { Alert, Button, Modal, Pagination, Spin } from 'antd'
import { useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { ApiError } from '@/shared/api/request'
import { ActionButton } from '@/shared/components/ActionButton'
import { randomId } from '@/shared/utils/crypto'
import { INTERFACE_CONFIG_LABEL, type InterfaceConfigCandidate, type InterfaceConfigCurrent, type InterfaceConfigItem, type InterfaceConfigSummary } from '../api/interfaceConfig.api'
import type { DependencyGraph } from '../api/apiDependency.contract'
import { configErrorLabel, useConfigCandidate, useConfigCandidateReady } from '../hooks/useInterfaceConfig'
import { configSaveSource, useConfigWorkspace, type ConfigSaveSource, type InterfaceConfigWorkspaceProps } from '../hooks/useConfigWorkspace'
import { useInterfaceSelectionGuard } from '../hooks/useInterfaceSelectionGuard'
import { fieldDraftWarning, useDependencyFieldDraft } from '../hooks/useDependencyFieldDraft'
import { useScenarioCurrentConflict } from '../hooks/useScenarioCurrentGuard'
import { ApiDependencyWorkspace } from './ApiDependencyWorkspace'
import { impactCounts, useMatchSummaryActions, useRemovalFlow } from '../hooks/useInterfaceConfigAside'
import { InterfaceConfigMatchSummary } from './InterfaceConfigMatchSummary'
import { InterfaceConfigPreflight } from './InterfaceConfigPreflight'
import { AdoptedCard, RunningCandidateTile } from './CandidateProvenance'
import { CandidateStageActions } from './CandidateStageActions'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import { InterfaceConfigSelectionReadOnly } from './InterfaceConfigSelection'
import type { InterfaceRemovalImpact } from '../utils/dependencyGraph'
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

type GraphView = Pick<ReturnType<typeof useConfigWorkspace>,
  'slot' | 'isCurrentView' | 'list' | 'shownId' | 'selected' | 'canChange' | 'isSaving'>

function useDependencyGraphView(requirementId: string, open: boolean, { slot, isCurrentView, list, shownId, selected, canChange, isSaving }: GraphView) {
  const [draft, setDraft] = useState<{ version: string; graph: DependencyGraph; source?: ConfigSaveSource }>()
  const adopted = adoptionSource(isCurrentView, shownId, slot, selected)
  const viewVersion = JSON.stringify([requirementId, shownId, adopted?.contentToken, isCurrentView, isCurrentView ? null : selected?.candidateToken])
  const hasGraph = Boolean(list?.graph)
  const graphEnabled = slot?.capabilities?.dependencyGraphEnabled === true
  const graph = draft?.graph ?? list?.graph ?? emptyGraph
  const currentDetail = useConfigCandidate(requirementId, isCurrentView ? shownId ?? undefined : undefined, open && hasGraph && canChange)
  const sourceDetail = isCurrentView ? currentDetail.data : selected
  const source = sourceDetail?.candidateId === shownId ? configSaveSource(sourceDetail) : undefined
  const version = JSON.stringify([viewVersion, source?.expectedCandidateToken, source?.expectedAttemptId])
  const stale = Boolean(draft && draft.version !== version)
  const fields = useDependencyFieldDraft({ version, graph, items: list?.items ?? [], validation: list?.validation })
  const canEditGraph = canChange && graphEnabled && hasGraph && (!shownId || Boolean(source) && !currentDetail.isError)
  function changeGraph(nextGraph: DependencyGraph) {
    if (fields.conflict || stale || !canEditGraph || isSaving()) return
    setDraft(previous => ({ version, source: previous?.source ?? source, graph: nextGraph }))
  }
  return { draft, setDraft, fields, graphEnabled, currentDetail, source, sourceDetail, canEditGraph, stale, adopted, changeGraph }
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

function CandidateRail({ workspace, others, latestCandidate, hasLatestTile, draft, running, leaveFields }: {
  workspace: ReturnType<typeof useConfigWorkspace>
  others: InterfaceConfigSummary[]
  latestCandidate?: string
  hasLatestTile: boolean
  draft: boolean
  running: boolean
  leaveFields: () => boolean
}) {
  const { seed, isCurrentView, currentId, shownId, list, selectionBusy, selectVersion, slot, state } = workspace
  const { candidates, latest, exact } = state
  return <div className={candidateStyles.scope}>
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
        selectedIsCurrent={false} disabled={selectionBusy || Boolean(draft)}
        onSelect={() => { if (leaveFields()) selectVersion() }} /> : null}
      <section className="gc-candidate-candidates" aria-label="候选版本">
        <div className="gc-candidate-section-head"><h3>其他候选</h3><span>{Math.max(0,
          (candidates.data?.total ?? 0) - Number(Boolean(currentId)) - Number(!isCurrentView)) + Number(running)} 个</span></div>
        {latest.error || exact.error || candidates.error ? <Alert type="error" title="候选或运行记录读取失败"
          action={<Button onClick={() => { void latest.refetch(); if (exact.error) void exact.refetch(); void candidates.refetch() }}>重试读取</Button>} /> : null}
        <div className="gc-candidate-grid">
          {running && <RunningCandidateTile />}
          {others.map(item => <button type="button" className="gc-candidate-tile" key={item.candidateId} disabled={selectionBusy || Boolean(draft)}
            onClick={() => { if (leaveFields()) selectVersion(item.candidateId) }}>
            <span className="gc-candidate-tile-name">候选 {item.candidateId.slice(0, 8)}</span>
            <span className="gc-candidate-tile-meta">{item.interfaceCount} 个接口{item.disposition === 'rejected' ? ' · 已拒绝' : ''}</span>
          </button>)}
          {hasLatestTile && <Button size="small" disabled={selectionBusy || Boolean(draft)}
            onClick={() => { if (leaveFields()) selectVersion(latestCandidate) }}>查看本次候选</Button>}
        </div>
        {!running && !others.length && !hasLatestTile && !candidates.isPending ? <p className="gc-candidate-empty">暂无其他候选</p> : null}
        {(candidates.data?.total ?? 0) > state.pageSize ? <Pagination size="small" current={state.page} pageSize={state.pageSize}
          onChange={state.setPage} total={candidates.data?.total} showSizeChanger={false} /> : null}
      </section>
    </div>
}

function StageActions({ workspace, editing, running, readError, onRetryRemoval, replayRemoval, canRetryRemoval, leaveFields, clearDraft }: {
  workspace: ReturnType<typeof useConfigWorkspace>
  editing: boolean
  running: boolean
  readError: unknown
  onRetryRemoval?: () => void
  replayRemoval?: () => Promise<void>
  canRetryRemoval: boolean
  leaveFields: () => boolean
  clearDraft: () => void
}) {
  const { state, can, localError, busy, canGenerate, isCurrentView, base, generate,
    selected, canReview, canAdopt, adopt, continuation, withConnection, retryExtraction, openExtraction, replay } = workspace
  const { pending, error, attempt } = state
  return <section className={candidateStyles.scope} aria-label="阶段操作">
    <div className="gc-candidate-dock">
      {pending?.uncertain ? <Alert type="warning" showIcon title="上次请求的结果尚未确认"
        action={<Button size="small" disabled={replayRemoval ? editing : pending.command.kind === 'continueExtraction' && !can('execute')}
          onClick={() => {
            if (replayRemoval) { void replayRemoval(); return }
            void replay().then(receipt => {
              if (receipt && (receipt.kind === 'create' || receipt.kind === 'edit' || receipt.kind === 'derive') &&
                'graph' in pending.command.body && pending.command.body.graph) clearDraft()
            })
          }}>重试上次请求</Button>} /> : null}
      {!pending?.uncertain && (localError || error) ? <Alert type="error" showIcon title={localError ?? error?.message}
        action={onRetryRemoval ? <Button size="small" disabled={!canRetryRemoval} onClick={onRetryRemoval}>重试移除</Button> : undefined} /> : null}
      {attempt?.status === 'failed' || attempt?.status === 'empty' ? <Alert type={attempt.status === 'empty' ? 'info' : 'warning'} showIcon
        title={attempt.status === 'empty' ? '未匹配到可加入的接口' : attempt.errorMessage || '自动匹配未完成'}
        description={attempt.warnings?.length ? '部分仓库或接口未能纳入匹配，请核对接口选集。' : undefined}
          action={canGenerate ? <Button size="small" autoInsertSpace={false} disabled={busy || running || editing} onClick={() => generate(attempt.attemptId)}>重试</Button> : undefined} />
        : attempt?.status === 'succeeded' && attempt.warnings?.length ? <Alert type="info" showIcon
          title="部分仓库或接口暂未纳入匹配，请核对接口选集。" /> : null}
      {canGenerate ? <div className="gc-candidate-gen-head">
        <span className="gc-candidate-gen-icon"><ThunderboltOutlined aria-hidden /></span>
        <div className="gc-candidate-gen-copy"><strong>生成新版本</strong><span>自动匹配接口</span></div>
        <Button type={isCurrentView ? 'primary' : 'default'} loading={running}
          disabled={busy || editing || Boolean(readError) || (!isCurrentView && !base)} onClick={() => generate()}>开始生成</Button>
      </div> : null}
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
      {continuation?.attemptId ? <Button onClick={() => { if (leaveFields()) openExtraction(continuation) }}>查看本次提取</Button> : null}
    </div>
  </section>
}


export function InterfaceConfigWorkspace(props: InterfaceConfigWorkspaceProps) {
  const { projectId, requirementId, open, onClose, inspectorContainer, inspectorActionContainer } = props
  const editingRef = useRef(false)
  const workspace = useConfigWorkspace(props, () => !editingRef.current)
  const { state, slot, currentId, awaitingCurrent, isCurrentView, list, shownId, can, canChange, canGenerate,
    busy, continuation, recovery, localError, setLocalError, readError, save, replay, viewKey } = workspace
  const { current, candidate, candidates, candidateId, result, pending, error, running } = state
  const { draft, setDraft, fields, graphEnabled, currentDetail, source, sourceDetail, canEditGraph, stale, adopted, changeGraph } =
    useDependencyGraphView(requirementId, open, workspace)
  const editing = Boolean(draft) || fields.dirty || fields.conflict
  useLayoutEffect(() => { editingRef.current = editing }, [editing])
  const validation = error && (error.command.kind === 'edit' || error.command.kind === 'derive' || error.command.kind === 'create') &&
    error.command.body.graph === draft?.graph ? error.validation : undefined
  const canAddInterfaces = canChange && !busy && !running && !readError && !editing
  const candidateReady = useConfigCandidateReady(requirementId, shownId)
  const canRemove = canAddInterfaces && candidateReady && (!shownId || Boolean(source))
  const { removalTarget, closeRemoval, impactChanged, reviewUnavailable, needsReview, canConfirmRemoval, visibleRemovalNotice, setRemovalNotice,
    undoNotice, undoAlreadyPresent, canUndoRemoval, removalCounts, removalFailure, pendingReview, removalUncertain, retryId, visibleUndoReceipt, replayRemoval,
    requestRemoval, confirmRemoval, retryRemoval, undoRemoval, dismissUndo } =
    useRemovalFlow({ requirementId, list, shownId: shownId ?? undefined, viewKey, source, canRemove, save, replay, pending, error, setLocalError,
      reviewConfig: candidateReady ? (shownId ? sourceDetail?.interfaceConfig : list) : undefined })
  const { focus, setFocus, locatedInterface, locateInterface, addInterface, setAddedNotice, visibleAddedNotice } =
    useMatchSummaryActions({ graph: fields.scope.graph, canAdd: canAddInterfaces, shownId: shownId ?? undefined, save })
  useInterfaceSelectionGuard(open && editing,
    draft ? '接口配置有未保存的修改，确定放弃并离开吗？' : fields.dirty ? fieldDraftWarning : undefined)
  async function saveGraph() {
    if (!draft || fields.dirty || fields.conflict || stale || busy || running || !canEditGraph) return
    const addInterfaceIds = [...new Set(draft.graph.scenarios.flatMap(item => item.steps.map(step => step.interfaceId)))]
    if (await save({ graph: draft.graph, addInterfaceIds }, draft.source)) setDraft(undefined)
  }
  function refresh() {
    if (awaitingCurrent) { void state.adoption.retry(); return }
    void (isCurrentView ? current.refetch() : candidate.refetch())
    if (isCurrentView && currentDetail.isEnabled) void currentDetail.refetch()
  }
  function close() {
    if (draft ? !window.confirm('接口配置有未保存的修改，确定放弃并离开吗？') : !fields.leave()) return
    fields.discard()
    setDraft(undefined)
    onClose()
  }
  const others = candidates.data?.items.filter(item => item.candidateId !== currentId && item.candidateId !== candidateId) ?? []
  const latestCandidate = (result?.status === 'succeeded' ? result.candidateId : undefined) ?? undefined
  const hasLatestTile = Boolean(latestCandidate && !others.some(item => item.candidateId === latestCandidate) &&
    latestCandidate !== currentId && latestCandidate !== candidateId)
  const footer = <StageActions workspace={workspace} editing={editing} running={running} readError={readError}
    onRetryRemoval={retryId ? () => requestRemoval(retryId) : undefined} canRetryRemoval={canRemove}
    replayRemoval={replayRemoval} leaveFields={fields.leave} clearDraft={() => setDraft(undefined)} />
  return <>
    <GenerationArtifactFrame open={open} hideHeader={Boolean(inspectorContainer)} title={INTERFACE_CONFIG_LABEL} onCancel={close}
      className={`${chainStyles.scope} ${canvasStyles.scope} ${configStyles.compact} generation-chain-modal`}>
      <div className={`tp-surface ${configStyles.surface} flex min-h-0 min-w-0 flex-1 flex-col overflow-auto`}>
        <header className="flex shrink-0 flex-wrap items-center justify-between gap-2 bg-(--app-list-toolbar-bg) px-3 py-2">
          {list && (list.matchReport?.actions.length
            ? <InterfaceConfigMatchSummary report={list.matchReport} items={list.items}
              canAdd={canAddInterfaces} busy={busy} onLocateInterface={locateInterface} onAddInterface={addInterface} />
            : <section aria-label="匹配结论" className="text-xs leading-5 text-(--srf-text-secondary)">
              {list.items.length} 个接口 · 该配置没有匹配记录
            </section>)}
          <div className="ms-auto flex min-w-0 flex-wrap items-center justify-end gap-1">
            <ActionButton operation="refresh" size="small" disabled={busy} loading={isCurrentView ? current.isFetching : candidate.isFetching} onClick={refresh} />
            {list?.graph && <InterfaceConfigPreflight graph={fields.scope.graph} validation={fields.scope.validation}
              label={id => fields.scope.items.find(item => item.interfaceId === id)?.name || id}
              onLocate={(scenarioId, stepId) => setFocus({ scenarioId, selection: stepId ? { type: 'step', id: stepId } : undefined, nonce: randomId() })} />}
            {draft && <Button size="small" disabled={busy || fields.conflict} onClick={() => { if (fields.leave()) setDraft(undefined) }}>放弃草稿</Button>}
            {canEditGraph && <Button size="small" type={draft ? 'primary' : 'default'} icon={<SaveOutlined aria-hidden />}
              disabled={!draft || stale || Boolean(readError) || fields.dirty || fields.conflict || running}
              loading={busy} onClick={() => void saveGraph()}>保存草稿</Button>}
          </div>
        </header>
        <div className="shrink-0 space-y-2 px-3 py-2 empty:hidden">
        {continuation ? <Alert showIcon type={continuation.errorCode || continuation.errorMessage ? 'warning' : 'success'}
          title={continuation.attemptId ? '已采用，可查看本次提取' : continuation.errorMessage || continuation.errorCode ? '已采用，配置提取未启动' : '已采用'}
          description={continuation.errorMessage} /> : null}
        {isCurrentView && recovery.isError && !continuation && !(recovery.error instanceof ApiError && recovery.error.status === 404) ?
          <Alert showIcon type="warning" title="配置提取记录读取失败" action={<Button onClick={() => void recovery.refetch()}>重试读取</Button>} /> : null}
        <ConfigReadNotice requirementId={requirementId} queries={state} awaiting={awaitingCurrent} error={readError} isCurrent={isCurrentView} />
        {visibleAddedNotice && <Alert type="success" showIcon closable onClose={() => setAddedNotice(undefined)}
          title={`已把「${visibleAddedNotice.interfaceName}」补入配置选集，${visibleAddedNotice.uncertain
            ? `动作「${visibleAddedNotice.actionName}」仍待核验`
            : `覆盖动作「${visibleAddedNotice.actionName}」`}`}
          description={`${visibleAddedNotice.kind === 'edit'
            ? `已补入正在查看的候选 ${visibleAddedNotice.candidateId.slice(0, 8)}`
            : `已派生新候选 ${visibleAddedNotice.candidateId.slice(0, 8)}`}。可从接口池加入场景，采用后才更新当前配置。`} />}
        {visibleRemovalNotice && <Alert type="success" showIcon closable onClose={() => setRemovalNotice(undefined)}
          title={`已从配置移除「${visibleRemovalNotice.name}」`}
          description={`影响 ${removalCounts!.scenarios} 个场景、${removalCounts!.steps} 个步骤、${removalCounts!.edges} 条连线。撤销只补回配置选集，被清理的场景步骤和连线需要重新添加。`}
          action={undoAlreadyPresent
            ? <span className="text-xs">接口已在选集中</span>
            : <Button size="small" disabled={!canUndoRemoval} onClick={() => void undoRemoval()}>撤销补回</Button>} />}
        {undoNotice && <Alert type="info" showIcon closable title={undoNotice} onClose={dismissUndo} />}
        {currentDetail.isError && !fields.conflict && canChange && graphEnabled && <Alert type="warning" showIcon
          title="读取依赖图编辑版本失败" action={<Button onClick={() => void currentDetail.refetch()}>重试读取</Button>} />}
        </div>
        {!fields.active && (awaitingCurrent || readError) ? null : !fields.active && (current.isPending || (!isCurrentView && candidate.isPending)) ? <Spin />
          : !list ? <p className="m-3 rounded-lg border border-dashed border-(--srf-card-border) px-3 py-6 text-center text-xs text-(--srf-text-secondary)">
            {canGenerate
              ? '当前没有可用的接口配置。可开始生成新版本。'
              : slot?.capabilities?.unifiedEnabled && slot.capabilities.matchEnabled
                ? '当前没有可用的接口配置。当前账号没有生成权限或权限尚未加载，无法在此新建配置。'
                : '当前没有可用的接口配置。自动匹配未启用，无法在此新建配置；请联系管理员开启自动匹配。'}
          </p>
            : list.graph ? <ApiDependencyWorkspace projectId={projectId} requirementId={requirementId} items={fields.scope.items}
                graph={fields.scope.graph} validation={fields.scope.validation} unsavedValidation={validation}
                adopted={adopted} currentSource={isCurrentView} fieldDirty={fields.dirty} editor={fields.editor} leaveFields={fields.leave} onDiscardFields={fields.discard}
                canImport={can('write')} editable={canEditGraph} canRemove={canRemove} onRemoveInterface={requestRemoval}
                restoredInterfaceId={visibleUndoReceipt?.interfaceId} locatedInterface={locatedInterface}
                dirty={Boolean(draft)} stale={stale}
                busy={busy || running} blocked={Boolean(readError) || !canEditGraph}
                onChange={changeGraph} focus={focus} />
              : <div className="p-3"><InterfaceConfigSelectionReadOnly items={list.items} /></div>}
      </div>
      {!inspectorActionContainer && footer}
    </GenerationArtifactFrame>
    {open && inspectorContainer && createPortal(<CandidateRail workspace={workspace} others={others}
      latestCandidate={latestCandidate} hasLatestTile={hasLatestTile} draft={Boolean(draft)} running={running}
      leaveFields={fields.leave} />, inspectorContainer)}
    {open && inspectorActionContainer && createPortal(footer, inspectorActionContainer)}
    <Modal open={Boolean(removalTarget)} title="从配置移除接口？" className={`tp-surface ${configStyles.surface}`} okText={needsReview ? '重新确认移除' : '从配置移除'}
      cancelText="取消" destroyOnHidden okButtonProps={{ danger: true, loading: busy && !removalUncertain, disabled: !canConfirmRemoval }}
      onOk={() => void confirmRemoval()} onCancel={closeRemoval}>
      {pendingReview && <p className="m-0 mb-2 text-xs text-(--srf-text-secondary) [overflow-wrap:anywhere]">
        {pendingReview.candidateId ? `原请求候选 ${pendingReview.candidateId}` : '原请求来源为历史配置'}
      </p>}
      {removalTarget && <RemovalDialogBody target={removalTarget} />}
      {impactChanged && <Alert className="mt-3" type="warning" showIcon title="配置版本已变化，请重新核对当前影响。" />}
      {reviewUnavailable && <Alert className="mt-3" type="warning" showIcon title="当前配置版本无法复核此接口。请刷新后从当前选集重新发起。" />}
      {removalUncertain && <Alert className="mt-3" type="warning" showIcon title="移除结果尚未确认"
        description="请求可能已送达。先重试上次请求，避免重复创建候选或重复移除。"
        action={<Button size="small" disabled={editing} onClick={() => void retryRemoval()}>重试上次请求</Button>} />}
      {removalFailure && <Alert className="mt-3" type="error" showIcon title={localError ?? error?.message} />}
    </Modal>
  </>
}

function RemovalDialogBody({ target }: { target: { item: InterfaceConfigItem; impact: InterfaceRemovalImpact[] } }) {
  const { item, impact } = target
  const counts = impactCounts(impact)
  return <div className="space-y-3 text-sm">
    <div className="rounded-lg border border-(--srf-card-border) p-2.5">
      <strong className="block [overflow-wrap:anywhere]">{item.name || '不可用接口'}</strong>
      <code className="mt-1 block text-xs text-(--srf-text-secondary) [overflow-wrap:anywhere]">
        {[item.method, item.fullPath || item.path || item.interfaceId].filter(Boolean).join(' ')}
      </code>
      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-(--srf-text-secondary)">
        <span>{item.softwareRepositoryName || '未关联仓库'}</span>
        <span>{item.source === 'manual' ? '手动添加' : '自动匹配'}</span>
        <span>{item.availability === 'available' ? '可用' : '已不可用'}</span>
      </div>
    </div>
    <Alert type="warning" showIcon title="这是配置级移除，不是「移除步骤」"
      description="接口会从配置选集移除并记入排除列表，重新匹配时不再纳入；所有场景中引用它的步骤、连线、场景输入、目标步骤和人工复核记录会被清理。" />
    <div className="rounded-lg border border-(--srf-card-border) p-2.5 text-xs">
      <strong>影响 {counts.scenarios} 个场景 · {counts.steps} 个步骤 · {counts.edges} 条连线</strong>
      {impact.length ? <ul className="my-1 list-inside list-disc space-y-1 text-(--srf-text-secondary) [overflow-wrap:anywhere]">
        {impact.map(scene => <li key={scene.scenarioId}>
          <strong className="text-(--srf-text)">{scene.title}</strong>
          <span>：移除步骤 {scene.steps.map(step => step.name).join('、')}</span>
          {scene.edges.length ? <span className="block">清理连线：{scene.edges.map(edge => edge.name).join('、')}</span> : null}
        </li>)}
      </ul> : <p className="m-0 mt-1 text-(--srf-text-secondary)">该接口没有编入任何场景，移除只改变配置选集，不会影响依赖图。</p>}
    </div>
    <p className="m-0 text-xs text-(--srf-text-secondary)">撤销只能把接口补回配置选集；被清理的场景步骤和连线需要重新添加。</p>
  </div>
}
