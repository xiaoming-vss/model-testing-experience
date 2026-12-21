import { useCandidateDetail } from '../hooks/useCandidateDetail'
import { useGenerationModels } from '../hooks/useGenerationModels'
import { CandidateSelfCheck } from './CandidateSelfCheck'
import { PerfAuditAction } from './PerfAuditAction'
import { PerfCandidateView } from './PerfCandidateView'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Checkbox, Empty, Input, Modal, Pagination, Radio, Select, Spin } from 'antd'
import { CandidateGenerateDock } from './CandidateDockActions'
import { useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { api, listItems } from '@/services/api'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { CANDIDATE_ACTIVE_POLL_INTERVAL, CANDIDATE_IDLE_POLL_INTERVAL } from '@/domain/runs/polling'
import { TextCodeEditor } from '@/shared/components/TextCodeEditor/TextCodeEditor'
import { randomId } from '@/shared/utils/crypto'
import { notify } from '@/shared/utils/toast'
import { UNSAVED_NAVIGATION_EVENT } from '@/shared/utils/unsavedChanges'
import { getErrorMessage, formatCompactTime } from '@/utils/format'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import { useRevisionAttachments } from '../hooks/useRevisionAttachments'
import { useGenerationStageLabels, type PerfTarget } from '../hooks/useRequirementGenerationChain'
import type { AdoptionCheck, CandidateAdoptBody, CandidateChainKind, CandidateRunBody, CandidateSourceSelection, CurrentSourceSelection } from '../api/generationCandidates.contract'
import type { GenerationChainStage, UiGenerationRunInputs, UiGenerationSourceCheck } from '../api/generationChain.api'
import { GenerationArtifactFrame } from './GenerationArtifactFrame'
import { CandidateStageActions } from './CandidateStageActions'
import { RevisionPanel } from './RevisionPanel'
import { UiGenerationInputsModal } from './UiGenerationInputsModal'
import { parseUiElementChecklist, surfaceMaterialCandidateId } from './uiStageVisual/uiElementChecklist'
import { UiGenerationSourceTrace } from './UiGenerationSourceTrace'
import { AdoptedCard, CandidateEvidenceCard, CandidateImportDock, CandidateModeTag, RecentCandidates, RunningCandidateTile, RunningFocusCard, SourceTraceCard } from './CandidateProvenance'
import { candidateLabel, candidateModeLabel, generationTooltipText, selectedMetaText } from './candidateMeta'
import { TraceablePointsView } from './TraceablePointsView'
import { GeneratedCasesReviewView } from './GeneratedCasesReviewView'
import { RequirementMaterialComparison } from './RequirementMaterialComparison'
import { HistoricalRelationView } from './HistoricalRelationView'
import { HistoricalCaseVerificationView } from './HistoricalCaseVerificationView'
import { RequirementReviewView } from './RequirementReviewView'
import { RequirementAnalysisDiagramView } from './RequirementAnalysisView'
import { CandidateImportModal } from './CandidateImportModal'
import { UiSurfaceElementImportDock } from './UiSurfaceElementImportModal'
import { sourceKind, useCandidateSources } from '../hooks/useCandidateSources'
import { useCandidateImport } from '../hooks/useCandidateImport'
import { ApiMatchImportHistory } from './ApiMatchImportHistory'
import { ApiMatchArtifactSource } from './ApiMatchArtifactSource'
import { ApiCandidateResultView, ApiConfigDiagramView } from './ApiConfigDiagramView'
import { normalizeApiConfigCases } from '../utils/apiConfigDiagram'
import { ApiDesignDiagramView } from './ApiDesignDiagramView'
import { UiStageVisual } from './uiStageVisual/UiStageVisual'
import type { UiGenerationStage } from '../utils/uiGenerationStage'
import { ModuleGenerationProgressPanel } from './ModuleGenerationProgressPanel'
import { buildRevisionTemplate, createQuestionRevisionDraft, getRevisionQuestions, revisionInstructionText } from '../utils/functionalRevision'
import { preparationLabel } from '../utils/generationStageDisplay'
import { formatJsonArtifact } from '../utils/artifactFormat'
import { stageContentStats } from '../utils/stageContentStats'
import { hasOnlyGeneratedCaseHistory } from '../utils/generatedCasesModel'
import type { UiGenerationSourceOptionsState } from './UiGenerationSourceConfig'
import chainStyles from '../styles/generation-chain.module.css'
import canvasStyles from '../styles/generation-canvas.module.css'
import candidateStyles from '../styles/candidate-workspace.module.css'
import caseArtifactStyles from '../styles/artifact-cases.module.css'
import uiStageStyles from '../styles/ui-stage-visual.module.css'

type SourceChoice = CandidateSourceSelection | CurrentSourceSelection
export type CandidateRunSourceGuard = { source: CurrentSourceSelection; onStart: () => void; onError: (error: unknown) => never }
const PAGE_SIZE = 20

function canRenderVisual(kind: CandidateChainKind, content: string) {
  if (kind !== 'requirement_analysis' && kind !== 'function') return true
  try {
    JSON.parse(content)
    return true
  } catch {
    return false
  }
}

/** A single stage workspace; it reads current content and candidates separately. */
export function CandidateStageWorkspace({ requirementId, requirementName = requirementId, projectId, kind, stage, open, onClose, chooseConnection, chooseGitlab, gitlabDialog, uiSourceOptions, onOpenProfile, inspectorContainer, inspectorActionContainer, initialCandidateId, perfTarget, openPerf, runSourceGuard }: {
  requirementId: string; requirementName?: string
  projectId: string
  kind: CandidateChainKind
  stage: GenerationChainStage
  open: boolean
  initialCandidateId?: string; perfTarget?:PerfTarget; openPerf?:(target:PerfTarget)=>void; runSourceGuard?: CandidateRunSourceGuard
  inspectorContainer?: HTMLElement | null
  inspectorActionContainer?: HTMLElement | null
  onClose: () => void
  chooseConnection: () => Promise<{ connectionId: string; instruction: string }>
  chooseGitlab?: (projectId: string) => Promise<string>
  gitlabDialog?: ReactNode
  uiSourceOptions?: UiGenerationSourceOptionsState
  onOpenProfile?: () => void
}) {
  const client = useQueryClient()
  const access = useProjectAccess(projectId)
  const stageLabel = useGenerationStageLabels(requirementId, open)
  const [uiInputsOpen, setUiInputsOpen] = useState(false)
  const [uiSourceCheck, setUiSourceCheck] = useState<(UiGenerationSourceCheck & { candidateId: string }) | null>(null)
  const [page, setPage] = useState(1)
  const [selectedId, setSelectedId] = useState(initialCandidateId ?? perfTarget?.candidateId ?? 'current')
  const [edit, setEdit] = useState<string | null>(null)
  const [editBaseline, setEditBaseline] = useState('')
  const [revisionOpen, setRevisionOpen] = useState(false)
  const [revisionInstruction, setRevisionInstruction] = useState('')
  const [revisionInitial, setRevisionInitial] = useState('')
  const revisionCandidate = useRef('')
  const revisionAttachments = useRevisionAttachments()
  const [includeReference, setIncludeReference] = useState(false)
  const [perfRepositories, setPerfRepositories] = useState<string[]>([])
  const perfProfile = uiSourceOptions?.data?.currentProfile
  const perfSources = perfProfile?.repositories.filter(r => ['backend','fullstack'].includes(r.role) && r.commit && !r.profileError) ?? []
  const [viewMode, setViewMode] = useState<'visual' | 'raw'>('visual')
  const [choices, setChoices] = useState<Record<string, SourceChoice>>({})
  const [sourcePages, setSourcePages] = useState<Record<string, number>>({})
  const [generateOpen, setGenerateOpen] = useState(false)
  const [connectionId, setConnectionId] = useState('')
  const [instruction, setInstruction] = useState('')
  const [pendingModel, setPendingModel] = useState<{ connectionId: string; instruction: string } | null>(null)
  const [check, setCheck] = useState<AdoptionCheck | null>(null)
  const pendingIds = useRef<Record<string, { key: string; id: string }>>({})
  const closeConfirmed = useRef(false)
  const wasActive = useRef(false)
  const pendingCandidateAttempt = useRef<string | undefined>(undefined)
  const current = useQuery({
    queryKey: ['candidateWorkflow', requirementId, kind, stage.stage, 'current'],
    queryFn: () => generationCandidatesApi.current(requirementId, kind, stage.stage),
    enabled: open,
    refetchInterval: query => query.state.data?.active ? CANDIDATE_ACTIVE_POLL_INTERVAL : CANDIDATE_IDLE_POLL_INTERVAL,
  })
  const candidates = useQuery({
    queryKey: ['candidateWorkflow', requirementId, kind, stage.stage, 'list', page],
    queryFn: () => generationCandidatesApi.list(requirementId, kind, stage.stage, page, PAGE_SIZE),
    enabled: open,
    refetchInterval: current.data?.active ? CANDIDATE_ACTIVE_POLL_INTERVAL : false,
  })
  const refetchCandidates = candidates.refetch
  useEffect(() => {
    const attemptId = pendingCandidateAttempt.current
    if (!attemptId) return
    const result = candidates.data?.items.find(item => item.currentAttemptId === attemptId)
    if (!result) return
    pendingCandidateAttempt.current = undefined
    if (selectedId === 'current' || selectedId === 'running') setSelectedId(result.candidateId)
  }, [candidates.data, selectedId])
  useEffect(() => {
    if (current.data?.active) wasActive.current = true
    else if (current.data && wasActive.current) {
      wasActive.current = false
      if (selectedId === 'running') setSelectedId('current')
      void refetchCandidates()
      void client.invalidateQueries({ queryKey: ['generationChain', requirementId] })
    }
  }, [current.data?.active, current.data, selectedId, refetchCandidates, client, requirementId])
  const selectedIsRunning = selectedId === 'running'
  const detailId = selectedId === 'current' ? (kind === 'api' || kind === 'perf' ? current.data?.candidateId : null) : selectedIsRunning ? null : selectedId
  const detail = useCandidateDetail(requirementId, kind, stage.stage, detailId, open)
  const sources = useCandidateSources(requirementId, kind, stage.upstreamStages, sourcePages, PAGE_SIZE, open)
  const finalStage = (kind === 'function' && stage.stage === 'detailed_cases')
    || (kind === 'perf' && stage.stage === 'perf_cases') || (kind === 'api' && stage.stage === 'generate') || (kind === 'ui' && stage.stage === 'ui_yaml')
  const targets = useQuery({
    queryKey: ['candidateWorkflow', requirementId, kind, 'targets'],
    queryFn: async () => kind === 'perf' ? listItems(await api.listPerfSuites(projectId)).map(item => ({ value: item.suiteId, label: item.name })) : kind === 'api'
      ? listItems(await api.getApiCollections(requirementId)).map(({ collectionId, name, effectiveImportId }) => ({ value: collectionId ?? '', label: name, effectiveImportId }))
      : listItems(await api.getUiTestSuites(requirementId)).map(item => ({ value: item.suiteId ?? '', label: item.name })),
    enabled: open && finalStage && kind !== 'function',
  })
  const candidate = selectedId === 'current' || selectedIsRunning ? undefined : detail.data
  const { content, format, materialContent, sourceTrace, perfReview } = (selectedId === 'current' ? current.data : selectedIsRunning ? undefined : candidate) ?? {}
  const uiChecklist = kind === 'ui' && stage.stage === 'ui_surface' ? parseUiElementChecklist(content) : null
  const isUiCollection = Boolean(uiChecklist)
  const rawModeLabel = format?.match(/^(yaml|json)$/i)?.[0].toUpperCase() ?? '原文'
  const visualEditable = stage.stage === 'historical_test_case_verification' || stage.stage === 'perf_plans' || kind === 'requirement_analysis' && stage.stage === 'extracting_text'
    || kind === 'function' && (stage.stage === 'case_names' || stage.stage === 'detailed_cases')
  const editingDirty = edit !== null && edit !== editBaseline
  const revisionDirty = Boolean((revisionInstruction !== revisionInitial && revisionInstructionText(revisionInstruction))
    || revisionAttachments.attachments.length)
  useEffect(() => {
    if (!editingDirty && !revisionDirty) return
    const warn = (event: BeforeUnloadEvent) => { event.preventDefault(); event.returnValue = '' }
    const navigation = (event: Event) => {
      if (!closeConfirmed.current && !window.confirm('有未保存的修改，确定放弃并离开吗？')) event.preventDefault()
    }
    const historyIndex = window.history.state?.idx
    let restoringHistory = false
    const popState = (event: PopStateEvent) => {
      if (restoringHistory) { restoringHistory = false; event.stopImmediatePropagation(); return }
      const nextIndex = event.state?.idx
      if (typeof historyIndex !== 'number' || typeof nextIndex !== 'number' || nextIndex === historyIndex) return
      if (!window.confirm('有未保存的修改，确定放弃并离开吗？')) {
        event.stopImmediatePropagation(); restoringHistory = true; window.history.go(historyIndex - nextIndex)
      }
    }
    window.addEventListener('beforeunload', warn)
    window.addEventListener(UNSAVED_NAVIGATION_EVENT, navigation)
    window.addEventListener('popstate', popState, true)
    return () => {
      window.removeEventListener('beforeunload', warn)
      window.removeEventListener(UNSAVED_NAVIGATION_EVENT, navigation)
      window.removeEventListener('popstate', popState, true)
    }
  }, [editingDirty, revisionDirty])
  const trialAvailable = stage.upstreamStages.some(name => name !== 'interface_config') && !['historical_requirement_relations', 'historical_test_case_verification'].includes(stage.stage)
  function sourceChoiceAt(name: string, index: number): SourceChoice | undefined {
    const chosen = choices[name]
    if (chosen) return chosen
    const info = sources[index]
    if (!info.data?.slot.candidateId || info.data.slot.invalidatedAt || info.data.count === 0) return undefined
    return { chainKind: sourceKind(name, kind), stage: name, sourceKind: 'current', expectedCurrentToken: info.data.slot.currentToken }
  }
  const selectedSourceList = stage.upstreamStages.map((name, index) => sourceChoiceAt(name, index)).filter((choice): choice is SourceChoice => Boolean(choice))
  const runMode = selectedSourceList.some(choice => choice.sourceKind === 'candidate') ? 'trial' : 'current'
  const upstreamLoading = sources.some(source => source.isPending)
  const upstreamFailed = sources.some(source => source.isError)
  const missingCurrentUpstream = sources.some(source => !source.data?.slot.candidateId || source.data.slot.invalidatedAt || source.data.count === 0)
  const {llmConnections,activeModels,selectedModelId} = useGenerationModels(projectId,generateOpen,connectionId)
  const runBlocked = upstreamLoading || upstreamFailed || !selectedModelId || llmConnections.isPending || llmConnections.isError || (runMode === 'current'
    ? missingCurrentUpstream
    : selectedSourceList.length !== stage.upstreamStages.length)
  const generateActionDisabled = !current.data || current.data.active || (!trialAvailable && (upstreamLoading || upstreamFailed || missingCurrentUpstream))
  function idFor(action: string, body: unknown) {
    const key = JSON.stringify(body)
    if (pendingIds.current[action]?.key !== key) pendingIds.current[action] = { key, id: randomId() }
    return pendingIds.current[action].id
  }
  function refresh() {
    void client.invalidateQueries({ queryKey: ['candidateWorkflow', requirementId] })
    void client.invalidateQueries({ queryKey: ['candidateRelations', requirementId] })
    void client.invalidateQueries({ queryKey: ['generationChain', requirementId] })
  }
  const operation = useMutation({
    mutationFn: async (action: () => Promise<void>) => action(),
    onError: err => notify.error({ title: '操作未完成', description: getErrorMessage(err) }),
    onSuccess: () => refresh(),
  })
  const {review,onReview,summary,openImport,closeImport,changeImportTarget,previewImport,importCurrent,importOpen,targetId,preview,setPreview,files,bindFile} =
    useCandidateImport({requirementId,projectId,kind,stage:stage.stage,current:current.data,perform,idFor,pendingIds})
  function perform(action: () => Promise<void>) { operation.mutate(action) }
  function changeSelection(id: string) {
    if ((editingDirty || revisionDirty) && !window.confirm('有未保存的修改，确定放弃吗？')) return
    closeImport()
    setEdit(null); setRevisionOpen(false); setRevisionInstruction(''); setRevisionInitial(''); revisionCandidate.current = ''; revisionAttachments.clearAttachments(); setCheck(null); setUiSourceCheck(null); setSelectedId(id)
  }
  useEffect(() => {
    if (!initialCandidateId && selectedId !== 'current' && selectedId === current.data?.candidateId && !editingDirty && !revisionDirty) setSelectedId('current')
  }, [initialCandidateId, selectedId, current.data?.candidateId, editingDirty, revisionDirty])
  function close() {
    if ((editingDirty || revisionDirty) && !window.confirm('有未保存的修改，确定放弃吗？')) return
    closeConfirmed.current = true
    closeImport()
    setEdit(null); setRevisionOpen(false); setRevisionInstruction(''); setRevisionInitial(''); revisionCandidate.current = ''; revisionAttachments.clearAttachments()
    onClose()
    queueMicrotask(() => { closeConfirmed.current = false })
  }
  async function executeRun(inputs?: UiGenerationRunInputs, modelOverride?: { connectionId: string; instruction: string }) {
      if (runMode === 'trial' && selectedSourceList.length !== stage.upstreamStages.length) throw new Error('请为每个上游阶段选择一份来源')
      const model = modelOverride ?? await chooseConnection()
      if (kind === 'ui' && !chooseGitlab) throw new Error('GitLab 授权选择不可用，请刷新页面')
      const withCode = stage.stage === 'perf_scenarios' && perfRepositories.length > 0
      if (withCode && (!chooseGitlab || !perfRepositories.every(id => perfSources.some(r => r.repositoryId === id)))) throw new Error('仓库画像已变化，请重新选择')
      const gitlabConnectionId = kind === 'ui' || withCode ? await chooseGitlab!(projectId) : undefined
      const input = { connectionId: model.connectionId, instruction: model.instruction, generationMode: runMode,
        ...(kind === 'perf' && includeReference ? {includePerfReference:true} : {}),
        ...(withCode ? { perfRepositoryIds: perfRepositories, sourceProfileCandidateId: perfProfile?.candidateId } : {}),
        ...(inputs ? { uiSurfaceBrowser: inputs.uiSurfaceBrowser, sourceRepositoryId: inputs.sourceRepositoryId, sourceProfileCandidateId: inputs.sourceProfileCandidateId, sourceCommitMode: inputs.sourceCommitMode } : {}),
        ...(gitlabConnectionId ? { gitlabConnectionId } : {}),
        ...(runMode === 'trial' ? { sourceSelections: selectedSourceList } : runSourceGuard ? { requiredCurrentSource: runSourceGuard.source } : {}) } as CandidateRunBody
      const requestId = idFor('run', inputs ? { ...input, uiSurfaceBrowser: inputs.browserRevision } : input)
      const result = await generationCandidatesApi.run(requirementId, kind, stage.stage, { ...input, requestId }).catch(input.requiredCurrentSource ? runSourceGuard?.onError : undefined)
      if (inputs?.uiSurfaceBrowser && result?.attemptId) {
        pendingCandidateAttempt.current = result.attemptId
        setPage(1)
      }
      delete pendingIds.current.run
      notify.success({ title: '已开始生成', description: '当前采用内容和已有候选会保留。' })
  }
  function run() {
    if (!trialAvailable) {
      if (kind === 'ui' && stage.stage === 'ui_surface') { setUiInputsOpen(true); return }
      runSourceGuard?.onStart(); perform(() => executeRun())
      return
    }
    openLatest()
  }
  function openLatest() {
    setChoices({}); setSourcePages({})
    setConnectionId(''); setInstruction(''); setPendingModel(null)
    setGenerateOpen(true)
  }
  function startGeneration() {
    if (!selectedModelId) return
    const model = { connectionId: selectedModelId, instruction }
    setGenerateOpen(false)
    if (kind === 'ui' && stage.stage === 'ui_surface') { setPendingModel(model); setUiInputsOpen(true); return }
    perform(() => executeRun(undefined, model))
  }
  function adoptionBody(): CandidateAdoptBody {
    if (!candidate?.currentAttemptId || !current.data?.currentToken) throw new Error('候选或当前内容已变化，请刷新后重试')
    const identity = { candidateId: candidate.candidateId, expectedCandidateToken: candidate.candidateToken,
      expectedAttemptId: candidate.currentAttemptId, expectedCurrentToken: current.data.currentToken }
    return { action: 'adopt', ...identity, requestId: idFor('adopt', identity) }
  }
  function adopt(continueAfter = false) {
    perform(async () => {
      let body = adoptionBody()
      const checked = await generationCandidatesApi.checkAdoption(requirementId, kind, stage.stage, body)
      setCheck(checked)
      if (!checked.canAdopt) return
      if (continueAfter) {
        const model = await chooseConnection()
        if (kind === 'ui' && !chooseGitlab) throw new Error('GitLab 授权选择不可用，请刷新页面')
        const gitlabConnectionId = kind === 'ui' ? await chooseGitlab!(projectId) : undefined
        const continuation = { continueAfter: true, connectionId: model.connectionId, instruction: model.instruction, ...(gitlabConnectionId ? { gitlabConnectionId } : {}) }
        body = { ...body, ...continuation, requestId: idFor('adopt-continue', { ...body, ...continuation }) }
      }
      const result = await generationCandidatesApi.adopt(requirementId, kind, stage.stage, body)
      delete pendingIds.current[continueAfter ? 'adopt-continue' : 'adopt']
      setCheck(null); if (!initialCandidateId) setSelectedId('current'); setPreview(null)
      if (result.continuationError) notify.warning({ title: '已采用该候选，下一阶段未启动', description: result.continuationError })
      else notify.success({ title: '已采用该候选', description: continueAfter ? '下一阶段已开始生成。' : '正式用例尚未改变。' })
    })
  }
  function save() {
    perform(async () => {
      if (!candidate?.currentAttemptId || edit === null) throw new Error('候选已变化，请刷新后重试')
      const body = { expectedCandidateToken: candidate.candidateToken, expectedAttemptId: candidate.currentAttemptId, content: edit }
      if (candidate.frozenAt || candidate.isCurrent || candidate.disposition !== 'available') {
        const requestId = idFor('derive', body)
        const result = await generationCandidatesApi.derive(requirementId, kind, stage.stage, candidate.candidateId, { ...body, requestId })
        delete pendingIds.current.derive
        setSelectedId(result.candidateId); notify.success({ title: '已保存为新候选', description: '原内容保持不变。' })
      } else {
        await generationCandidatesApi.edit(requirementId, kind, stage.stage, candidate.candidateId, body)
        notify.success({ title: '候选已保存' })
      }
      setEdit(null)
    })
  }
  function startEdit() {
    if (!candidate) return
    const formatted = formatJsonArtifact(candidate.content)
    setEditBaseline(formatted)
    setEdit(formatted)
  }
  function cancelEdit() {
    if (!editingDirty || window.confirm('放弃未保存的修改？')) setEdit(null)
  }
  function revise(connectionId: string) {
    perform(async () => {
      const instruction = revisionInstructionText(revisionInstruction)
      if (!candidate?.currentAttemptId || !instruction) throw new Error('候选或优化指令已变化，请刷新后重试')
      if (kind === 'ui' && !chooseGitlab) throw new Error('GitLab 授权选择不可用，请刷新页面')
      const gitlabConnectionId = kind === 'ui' ? await chooseGitlab!(projectId) : undefined
      const body = { expectedCandidateToken: candidate.candidateToken, expectedAttemptId: candidate.currentAttemptId,
        connectionId, instruction, attachmentFileIds: revisionAttachments.attachments.map(item => item.fileId),
        ...(gitlabConnectionId ? { gitlabConnectionId } : {}) }
      await generationCandidatesApi.revise(requirementId, kind, stage.stage, candidate.candidateId, { ...body, requestId: idFor('revise', { ...body, candidateId: candidate.candidateId }) })
      delete pendingIds.current.revise; setRevisionOpen(false); setRevisionInstruction(''); setRevisionInitial(''); revisionCandidate.current = ''; revisionAttachments.clearAttachments()
      notify.success({ title: '已开始优化', description: '将生成新候选；原候选和当前内容会保留。' })
    })
  }
  function openRevision() {
    if (!candidate) return
    if (revisionCandidate.current !== candidate.candidateId) {
      const questions = getRevisionQuestions(candidate.content)
      const initial = stage.stage === 'requirement_review' ? ''
        : kind === 'requirement_analysis' && questions.length ? createQuestionRevisionDraft(questions)
          : buildRevisionTemplate(questions, '答复')
      revisionCandidate.current = candidate.candidateId
      setRevisionInitial(initial)
      setRevisionInstruction(initial)
    }
    setRevisionOpen(true)
  }
  function dispose(action: 'reject' | 'delete') {
    perform(async () => {
      if (!candidate) throw new Error('候选已变化，请刷新后重试')
      const body = { action, expectedCandidateToken: candidate.candidateToken } as const
      const requestId = idFor('dispose', { ...body, candidateId: candidate.candidateId })
      await generationCandidatesApi.dispose(requirementId, kind, stage.stage, candidate.candidateId, { ...body, requestId })
      delete pendingIds.current.dispose; if (!initialCandidateId) setSelectedId('current'); notify.success({ title: action === 'reject' ? '已拒绝此候选' : '已删除此候选' })
    })
  }
  function checkUiSource() {
    perform(async () => {
      const id = selectedId === 'current' ? current.data?.candidateId : candidate?.candidateId
      if (!id || !chooseGitlab) throw new Error('候选或 GitLab 授权不可用，请刷新后重试')
      const selected = selectedId === 'current'
        ? await generationCandidatesApi.detail(requirementId, kind, stage.stage, id)
        : candidate
      if (!selected || (selectedId === 'current' && !selected.isCurrent)) throw new Error('当前内容已变化，请刷新后重试')
      const gitlabConnectionId = await chooseGitlab(projectId)
      const result = await generationCandidatesApi.checkUiSource(requirementId, stage.stage, id, {
        expectedCandidateToken: selected.candidateToken, gitlabConnectionId,
      })
      setUiSourceCheck({ ...result, candidateId: id })
    })
  }
  const loading = operation.isPending
  // 画布内阅读时，候选内容与阶段操作分别挂到详情侧栏的内容区和底部操作区。
  const sidebarMode = Boolean(inspectorContainer && inspectorActionContainer)
  const revisionHost = inspectorContainer ? inspectorContainer.closest<HTMLElement>('.gc-inspector') ?? inspectorContainer : null
  const selectedIsCurrent = selectedId === 'current'
  const selectedIsAdopted = selectedIsCurrent || (!selectedIsRunning && (current.data ? current.data.candidateId === selectedId : Boolean(candidate?.isCurrent)))
  const selectedCandidateId = selectedIsCurrent ? current.data?.candidateId ?? '' : candidate?.candidateId ?? selectedId
  const visibleCandidates = (candidates.data?.items ?? []).filter(item => !item.isCurrent && item.candidateId !== current.data?.candidateId)
  const otherCandidates = visibleCandidates.filter(item => item.candidateId !== selectedId)
  const currentSummary = (candidates.data?.items ?? []).find(item => item.isCurrent || item.candidateId === current.data?.candidateId)
  const showRunningTile = Boolean(current.data?.active && !selectedIsRunning)
  const otherCount = Math.max(0, (candidates.data?.total ?? 0) - (current.data?.candidateId ? 1 : 0) - (!selectedIsAdopted && candidate ? 1 : 0))
  const selectedMeta = selectedMetaText({ selectedIsCurrent: selectedIsAdopted, currentCandidateId: current.data?.candidateId, summary: currentSummary, candidate })
  const contentStats = useMemo(() => stageContentStats(stage.stage, content, materialContent, perfReview), [content, materialContent, stage.stage, perfReview])
  const hasVisualView = kind !== 'requirement_analysis' || stage.stage === 'requirement_review' || stage.stage === 'extracting_text' || stage.stage === 'historical_requirement_relations' || stage.stage === 'historical_test_case_verification'
  const finalApiReading = kind === 'api' && stage.stage === 'generate' && edit === null
  const apiReview = useMemo(() => finalApiReading ? normalizeApiConfigCases(content ?? undefined, true) : null, [content, finalApiReading])
  const rawView = Boolean(content) && !apiReview && (finalApiReading || !hasVisualView || (edit !== null && !visualEditable) || viewMode === 'raw' || !canRenderVisual(kind, edit ?? content ?? ''))
  const readingRaw = rawView && edit === null
  const edgeToEdgeRaw = readingRaw && sidebarMode
  // 范围分析、历史需求关联和历史用例核验阅读态自带左右分栏和滚动；测试点与完整用例图谱使用全宽画布工作台。以上阅读态不再叠加外层 16px 内距。
  const edgeToEdgeRail = sidebarMode && Boolean(content) && !rawView && (kind === 'perf' || (kind === 'function' && stage.stage === 'requirement_analysis') || stage.stage === 'historical_requirement_relations' || stage.stage === 'historical_test_case_verification')
  const edgeToEdgeGraph = sidebarMode && Boolean(content) && !rawView && kind === 'function' && (stage.stage === 'case_names' || stage.stage === 'detailed_cases')
  const selectedUiSourceInputs = selectedIsCurrent ? current.data?.sourceInputs : candidate?.sourceInputs
  const sourceTraceView = <SourceTraceCard sourceTrace={sourceTrace} stage={stage} kind={kind} selectedIsCurrent={selectedIsCurrent} detailPending={detail.isPending} stageLabel={stageLabel} />
  const focusCard = selectedIsRunning ? <RunningFocusCard activeRunId={stage.activeRunId} /> : <section className="gc-candidate-focus" aria-label="当前查看">
    <div className="gc-candidate-focus-head">
      <span className={`gc-candidate-focus-kind${selectedIsAdopted ? ' is-current' : ''}`}><span aria-hidden="true" />{selectedIsAdopted ? '当前采用' : '候选'}</span>
      <span className="gc-candidate-focus-id">{selectedCandidateId ? <span className="gc-candidate-mono">{selectedCandidateId.slice(0, 8)}</span> : '—'}</span>
      <CandidateModeTag candidate={selectedIsAdopted ? undefined : candidate} />
      {selectedIsAdopted && current.data?.invalidatedAt ? <span className="gc-candidate-pill is-warn">已采用 · 待更新</span> : null}
      {selectedIsCurrent && current.data?.active ? <span className="gc-candidate-pill is-trial">生成中</span> : null}
      {!selectedIsCurrent && candidate?.disposition === 'rejected' ? <span className="gc-candidate-pill is-danger">已拒绝</span> : null}
    </div>
    <div className="gc-candidate-focus-meta">{selectedMeta}</div>
    {!apiReview ? <div className="gc-candidate-focus-tools">
      {content && hasVisualView && (edit === null || visualEditable) ? <Radio.Group className="gc-candidate-view-switch" size="small" value={finalApiReading ? 'raw' : viewMode} onChange={event => setViewMode(event.target.value)} options={[{ label: '可视化', value: 'visual', disabled: finalApiReading }, { label: rawModeLabel, value: 'raw' }]} optionType="button" /> : <span />}
    </div> : null}
    {sourceTraceView}
    {detail.data?.apiMatchContext ? <ApiMatchArtifactSource context={detail.data.apiMatchContext}
      generated={detail.data.apiMatchCaseSources} designGaps={detail.data.apiMatchDesignCoverage?.coverageGaps} /> : null}
    {kind === 'api' && stage.stage === 'generate' ? <ApiMatchImportHistory key={requirementId} requirementId={requirementId}
      candidateId={detail.data?.candidateId} context={detail.data?.apiMatchContext} targets={targets.data} /> : null}
    {contentStats ? <div className="gc-candidate-stats" aria-label="内容概况">{contentStats.map(([value, unit]) => <span key={unit}><b>{value}</b> {unit}</span>)}</div> : null}
    {selectedIsAdopted && current.data?.invalidatedAt && current.data.invalidatedReason ? <p className="gc-candidate-reason">{current.data.invalidatedReason}</p> : null}
    {kind === 'ui' && selectedUiSourceInputs ? <div className="gc-candidate-ui-source"><UiGenerationSourceTrace source={selectedUiSourceInputs} materialCandidateId={uiChecklist?.materialCandidateId ?? surfaceMaterialCandidateId(content)} /><Button size="small" disabled={loading} onClick={checkUiSource}>检查分支更新</Button></div> : null}
    {uiSourceCheck && uiSourceCheck.candidateId === (selectedIsCurrent ? current.data?.candidateId : candidate?.candidateId) ? <Alert showIcon type={uiSourceCheck.changed ? 'warning' : 'info'} title={uiSourceCheck.changed ? '分支已有新提交，候选仍使用冻结的 commit。' : '分支 HEAD 与冻结 commit 一致。'} description={`冻结：${uiSourceCheck.pinnedCommit}；当前：${uiSourceCheck.currentCommit}`} /> : null}
  </section>
  const adoptedCard = <AdoptedCard current={current.data} summary={currentSummary} selectedIsCurrent={selectedIsCurrent} onSelect={() => changeSelection('current')} />
  const candidateGrid = <section className="gc-candidate-candidates" aria-label="候选版本">
    <div className="gc-candidate-section-head"><h3>其他候选</h3><span>{candidates.isPending ? '' : `${otherCount + (showRunningTile ? 1 : 0)} 个`}</span></div>
    {candidates.isPending ? <Spin size="small" /> : null}
    {candidates.error ? <Alert type="error" showIcon title={getErrorMessage(candidates.error)} action={<Button size="small" onClick={() => void candidates.refetch()}>重试</Button>} /> : null}
    {otherCandidates.length || showRunningTile ? <div className="gc-candidate-grid" role="group" aria-label="选择候选版本">
      {showRunningTile ? <RunningCandidateTile onSelect={() => changeSelection('running')} /> : null}{otherCandidates.map(item => <button key={item.candidateId} type="button" className="gc-candidate-tile" onClick={() => changeSelection(item.candidateId)}
        title={`${candidateLabel(item)}${item.disposition === 'rejected' ? ' · 已拒绝' : ''}`}>
        <span className="gc-candidate-tile-name">候选 {item.candidateId.slice(0, 8)}</span>
        <span className="gc-candidate-tile-meta">{candidateModeLabel(item)} · {formatCompactTime(item.createdAt)}</span>
        {item.disposition === 'rejected' ? <span className="gc-candidate-tile-state">已拒绝</span> : null}
      </button>)}
    </div> : !candidates.isPending ? <p className="gc-candidate-empty">暂无其他候选，生成后会显示在这里。</p> : null}
    {(candidates.data?.total ?? 0) > PAGE_SIZE ? <Pagination size="small" current={page} pageSize={PAGE_SIZE} total={candidates.data?.total} onChange={setPage} showSizeChanger={false} /> : null}
  </section>
  const inspectorBody = <>
    {focusCard}
    {!selectedIsAdopted ? adoptedCard : null}
    {current.error ? <Alert showIcon type="error" title="当前内容读取失败" description={getErrorMessage(current.error)} action={<Button size="small" onClick={() => void current.refetch()}>重试</Button>} /> : null}
    {candidateGrid}
    <div className="gc-candidate-info-group">
      <CandidateEvidenceCard sourceTrace={sourceTrace} stage={stage} kind={kind} selectedIsCurrent={selectedIsCurrent}
        current={current.data} candidate={candidate} stageLabel={stageLabel} onLatest={access.can('execute') && !loading ? openLatest : undefined} />
      <RecentCandidates items={candidates.data?.items ?? []} />
    </div>
  </>
  const canExecute = access.can('execute')
  const generateConfig = { trialAvailable: Boolean(trialAvailable), loading, disabled: Boolean(generateActionDisabled), run }
  const perfAuditAction = kind === 'perf' && canExecute && detail.data ? <PerfAuditAction key={detail.data.candidateId} candidate={detail.data} projectId={projectId} requirementId={requirementId} stage={stage.stage} disabled={Boolean(loading || current.data?.active || editingDirty)} perform={perform} /> : null
  const canAdopt = Boolean(!isUiCollection && candidate && access.can('review') && candidate.disposition === 'available' && !selectedIsAdopted)
  const canEdit = Boolean(!isUiCollection && candidate && !candidate.apiMatchContext && access.can('write') && candidate.currentAttemptId)
  const canRevise = Boolean(!isUiCollection && candidate && canExecute && candidate.disposition === 'available' && candidate.currentAttemptId)
  const canDispose = Boolean(candidate && access.can('write') && !selectedIsAdopted)
  const candidateActions = candidate && (!selectedIsAdopted || edit !== null || revisionOpen) ? <section className="gc-candidate-dock" aria-label="阶段操作">
    <CandidateStageActions
      candidate={candidate} stageLabel={stageLabel} continueLabel={stage.stage === 'historical_requirement_relations' ? '采用并核验历史用例' : '采用并生成下一阶段'}
      reviewOnly={isUiCollection} canAdopt={canAdopt} canContinue={canAdopt && canExecute && Boolean(stage.continuationStage)} canEdit={canEdit} canRevise={canRevise} canDispose={canDispose}
      loading={loading} editing={edit !== null} revisionOpen={revisionOpen} revisionDirty={revisionDirty} currentActive={Boolean(current.data?.active)}
      generate={canExecute ? generateConfig : undefined} onAdopt={adopt} onEdit={startEdit} onSave={save} onCancelEdit={cancelEdit} onRevise={openRevision} onDispose={dispose}
    />
    {edit === null ? perfAuditAction : null}
    {check && !check.canAdopt ? <Alert showIcon type="warning" title="还不能采用" description={<ul>{check.blockingSources.map(item => <li key={`${item.chainKind}:${item.stage}`}>{stageLabel(item.stage)}：内容或来源已变化，请刷新后重试</li>)}</ul>} /> : null}
  </section> : null
  const elementImportDock = kind === 'ui' && stage.stage === 'ui_surface' && !isUiCollection && access.can('write') && selectedIsCurrent && current.data?.candidateId && !current.data.invalidatedAt ? <UiSurfaceElementImportDock requirementId={requirementId} currentToken={current.data?.currentToken} candidateId={current.data.candidateId} generate={canExecute ? generateConfig : undefined} /> : null
  const importDock = canExecute && finalStage && selectedIsCurrent && !current.data?.functionReview && current.data?.candidateId && !current.data.invalidatedAt && !(stage.stage === 'detailed_cases' && hasOnlyGeneratedCaseHistory(current.data.content)) ? <CandidateImportDock kind={kind} loading={loading} onOpenImport={openImport} generate={generateConfig} extra={perfAuditAction} /> : null
  const generateDock = canExecute ? <CandidateGenerateDock tooltip={generationTooltipText(Boolean(trialAvailable))} loading={loading} disabled={Boolean(generateActionDisabled)} onRun={run} extra={perfAuditAction} /> : null
  const inspectorDock = candidateActions ?? elementImportDock ?? importDock ?? generateDock
  const showModuleProgress = Boolean(!stage.casePreparation && stage.moduleGeneration && (stage.state === 'running' || stage.state === 'failed') && (selectedIsRunning || (!current.isPending && !content && !current.data?.candidateId)))
  // 阅读态把优化面板放进右侧阶段栏；弹窗态仍放在正文下方。
  const revisionProps = { projectId, value: revisionInstruction, onChange: setRevisionInstruction, loading, onSubmit: revise, onCancel: () => setRevisionOpen(false), ...(kind === 'ui' ? {} : { attachments: revisionAttachments.attachments, onAddAttachment: revisionAttachments.addAttachment, onRemoveAttachment: revisionAttachments.removeAttachment }) }
  return <><GenerationArtifactFrame hideHeader={sidebarMode} open={open} onCancel={close} title={`${stage.label} · 候选与当前内容`} className={`${chainStyles.scope} ${canvasStyles.scope} ${candidateStyles.scope} ${caseArtifactStyles.scope} ${uiStageStyles.scope} generation-chain-modal`} footer={null}>
    <div className={`flex min-h-0 flex-1 flex-col gap-3 ${apiReview || (kind === 'perf' && !rawView) ? 'overflow-hidden' : 'overflow-auto'} ${edgeToEdgeRaw || edgeToEdgeRail || edgeToEdgeGraph ? 'p-0' : 'p-4'}`}>
      {stage.state === 'failed' ? <Alert showIcon type="error" title={stage.errorMessage || '阶段执行失败，Worker 未返回具体原因'} /> : null}
      <section className="flex min-h-0 min-w-0 flex-1 flex-col">
          {showModuleProgress && stage.moduleGeneration ? <ModuleGenerationProgressPanel key={stage.moduleGeneration.attemptId} progress={stage.moduleGeneration} /> : null}
          {detail.isPending && selectedId !== 'current' && !selectedIsRunning ? <Spin /> : null}
          {detail.error && selectedId !== 'current' && !selectedIsRunning ? <Alert showIcon type="error" title="候选读取失败" description={getErrorMessage(detail.error)} action={<Button onClick={() => void detail.refetch()}>重试</Button>} /> : null}
          {candidate?.agentCheck && edit === null && candidate.snapshotId === candidate.agentCheck.snapshotId
            ? <CandidateSelfCheck check={candidate.agentCheck} /> : null}
          {selectedIsRunning ? (!showModuleProgress ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={preparationLabel(stage) ?? "正在生成新候选，完成后自动显示为候选"} /> : null) : content ? <div className="min-h-0 flex-1 flex flex-col">
            <div className={readingRaw ? 'gc-reading-body min-h-0 flex-1 flex flex-col' : 'flex min-h-0 min-w-0 w-full flex-1 flex-col'}>
              {apiReview ? <ApiCandidateResultView key={detailId} data={apiReview}
                sources={detail.data?.candidateId === detailId && detail.data?.content === content ? detail.data.apiMatchCaseSources : undefined} />
                : rawView ? (edit === null
                ? <div className="gc-artifact-scroll is-raw"><TextCodeEditor value={formatJsonArtifact(content)} readOnly ariaLabel={selectedId === 'current' ? '当前内容' : '候选内容'} language="auto" /></div>
                : <TextCodeEditor value={edit} onChange={setEdit} readOnly={false} ariaLabel={selectedId === 'current' ? '当前内容' : '候选内容'} language="auto" />)
                : kind === 'requirement_analysis'
                  ? stage.stage === 'requirement_review' ? <RequirementReviewView content={content} /> : stage.stage === 'historical_requirement_relations' ? <HistoricalRelationView content={content} materialContent={materialContent} projectId={projectId} /> : stage.stage === 'historical_test_case_verification' ? <HistoricalCaseVerificationView key={selectedCandidateId} content={edit ?? content} onChange={edit !== null ? setEdit : undefined} materialContent={materialContent} projectId={projectId} /> : <RequirementMaterialComparison content={edit ?? content} editable={edit !== null} onChange={edit !== null ? setEdit : undefined} />
                  : kind === 'function'
                    ? stage.stage === 'requirement_analysis' ? <RequirementAnalysisDiagramView content={content} materialContent={materialContent ?? undefined} />
                      : stage.stage === 'case_names' ? <TraceablePointsView content={edit ?? content} materialContent={materialContent ?? undefined} rootTitle={stage.label} requirementName={requirementName} onChange={edit !== null ? setEdit : undefined} />
                        : <GeneratedCasesReviewView key={selectedCandidateId} content={edit ?? content}
                          review={selectedIsCurrent ? review : undefined} imported={Boolean(selectedIsCurrent && current.data?.functionReview)}
                          onReview={importDock && kind === 'function' ? onReview : undefined} rootTitle={stage.label} onChange={edit !== null ? setEdit : undefined} allowDelete />
                    : kind === 'perf' ? <PerfCandidateView key={selectedCandidateId} content={edit ?? content} review={edit === null ? perfReview : undefined} onChange={edit !== null ? setEdit : undefined}
                        location={openPerf && edit === null && !revisionOpen && !loading && detail.data && detail.data.content === content ? {
                          requirementId, stage: stage.stage, candidate: detail.data, open: openPerf,
                          itemId: perfTarget?.candidateId === selectedCandidateId && perfTarget.snapshotId === detail.data.snapshotId ? perfTarget.itemId : undefined,
                        } : undefined} /> : kind === 'api'
                      ? stage.stage === 'interface_extract' ? <ApiConfigDiagramView content={content} />
                        : <ApiDesignDiagramView content={content} onShowRaw={() => setViewMode('raw')} />
                      : <UiStageVisual stage={stage.stage as UiGenerationStage} content={content} onShowRaw={() => setViewMode('raw')} />}</div>
          </div> : !detail.isPending && !current.isPending && !showModuleProgress ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="此阶段还没有可查看的内容" /> : null}
          {open && revisionOpen && candidate ? <RevisionPanel host={sidebarMode ? revisionHost : undefined} {...revisionProps} /> : null}
        </section>
    </div>
  </GenerationArtifactFrame>
    {sidebarMode && open && !revisionOpen && inspectorContainer ? createPortal(inspectorBody, inspectorContainer) : null}
    {sidebarMode && open && !revisionOpen && inspectorActionContainer && inspectorDock ? createPortal(inspectorDock, inspectorActionContainer) : null}
    <CandidateImportModal
      open={importOpen} projectId={projectId} datasets={current.data?.perfDatasets} files={files} bindFile={bindFile}
      kind={kind}
      candidateId={current.data?.candidateId ?? undefined}
      targetId={targetId}
      targetOptions={targets.data ?? []}
      targetsLoading={targets.isPending}
      targetsError={targets.error ? getErrorMessage(targets.error) : null}
      summary={summary} preview={preview} matchContext={selectedIsCurrent ? detail.data?.apiMatchContext : undefined}
      loading={loading}
      onTargetChange={changeImportTarget}
      onPreview={previewImport}
      onImport={importCurrent}
      onClose={closeImport}
    />
    {gitlabDialog}
    {generateOpen ? <Modal open centered destroyOnHidden width={520} title="生成新版本" okText="开始生成" cancelText="取消"
      onCancel={() => setGenerateOpen(false)} onOk={startGeneration} confirmLoading={loading}
      okButtonProps={{ disabled: runBlocked }} mask={{ closable: false }}>
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-2">
          {kind === 'perf' && stage.stage !== 'perf_plans' && <Checkbox checked={includeReference} onChange={event => setIncludeReference(event.target.checked)}>
            {stage.stage === 'perf_scenarios' ? '参考当前采用的功能用例' : '参考当前采用的 API 用例'}
          </Checkbox>}
          {stage.stage === 'perf_scenarios' && <>
            <span>源码依据（可多选）</span>
            <Select aria-label="性能分析仓库" mode="multiple" allowClear loading={uiSourceOptions?.loading} value={perfRepositories} onChange={setPerfRepositories}
              placeholder="仅分析需求和接口" options={perfSources.map(r => ({value:r.repositoryId,label:r.pathWithNamespace+' · '+r.commit.slice(0,8)}))} />
            {uiSourceOptions?.error ? <Alert type="warning" title="仓库画像读取失败，可重试或仅分析需求和接口" action={<Button onClick={uiSourceOptions.reload}>重试</Button>}/> : null}
          </>}
          {upstreamLoading ? <span className={candidateStyles.dialogHint}>正在读取上游来源…</span> : null}
          {stage.upstreamStages.map((name, index) => {
            const info = sources[index]
            const upstreamKind = sourceKind(name, kind)
            const chosen = sourceChoiceAt(name, index)
            if (name === 'interface_config') {
              const slot = info.data?.slot
              return <div key={name} className="flex flex-col gap-1">
                <span className={candidateStyles.dialogHint}>接口匹配</span>
                {info.isPending ? '正在读取接口清单…' : info.error ? getErrorMessage(info.error)
                  : chosen ? <span>当前采用 {slot?.candidateId?.slice(0, 8)} · {info.data.count} 个接口</span>
                    : <span>请先在仓库画像的接口匹配中采用非空接口清单。</span>}
              </div>
            }
            const options = [
              ...(info.data?.slot.candidateId && !info.data.slot.invalidatedAt ? [{ value: 'current', label: kind === 'perf' ? '当前采用 ' + info.data.slot.candidateId.slice(0, 8) : '当前采用内容' }] : []),
              ...(info.data?.list.items ?? []).filter(item => trialAvailable && item.disposition === 'available').map(item => ({ value: item.candidateId, label: candidateLabel(item) })),
            ]
            return <div className="flex flex-col gap-1" key={name}><span className={candidateStyles.dialogHint}>{stageLabel(name)}</span><Select className="w-full" aria-label={`选择 ${stageLabel(name)} 来源`} placeholder="请选择一份来源" loading={info.isPending} value={chosen?.sourceKind === 'current' ? 'current' : chosen?.candidateId} options={options} onChange={value => {
              if (value === 'current' && info.data?.slot.currentToken) setChoices(old => ({ ...old, [name]: { chainKind: upstreamKind, stage: name, sourceKind: 'current', expectedCurrentToken: info.data!.slot.currentToken } }))
              else { const item = info.data?.list.items.find(candidateItem => candidateItem.candidateId === value); if (item) setChoices(old => ({ ...old, [name]: { chainKind: upstreamKind, stage: name, sourceKind: 'candidate', candidateId: item.candidateId, snapshotId: item.snapshotId, expectedCandidateToken: item.candidateToken } })) }
            }} />{(info.data?.list.total ?? 0) > PAGE_SIZE ? <Pagination size="small" current={sourcePages[name] ?? 1} pageSize={PAGE_SIZE} total={info.data?.list.total} onChange={next => setSourcePages(old => ({ ...old, [name]: next }))} showSizeChanger={false} /> : null}{info.error ? <span className={candidateStyles.dialogHint}>来源读取失败：{getErrorMessage(info.error)}</span> : null}</div>
          })}
          {upstreamFailed ? <Alert showIcon type="error" title="上游来源读取失败，请刷新后重试。" />
            : !upstreamLoading && runMode === 'current' && missingCurrentUpstream ? <Alert showIcon type="info" title="请先采用有效的上游内容，或选择候选进行试生成。" /> : null}
        </div>
        <section className="flex flex-col gap-2 border-t border-[var(--app-surface-divider)] pt-4">
          <strong className="text-[12.5px] font-semibold text-[var(--app-surface-text)]">使用的模型</strong>
          {llmConnections.isPending ? <span className={candidateStyles.dialogHint}>正在读取本人 LLM 授权…</span>
            : llmConnections.error ? <Alert showIcon type="error" title={getErrorMessage(llmConnections.error)} />
              : activeModels.length === 0 ? <Alert showIcon type="warning" title="暂无可用的本人 LLM 授权，请先在基础服务中配置。" />
                : <Select className="w-full" aria-label="本次使用的模型" placeholder="请选择本人 LLM 授权" value={selectedModelId || undefined} options={activeModels.map(item => ({ value: item.connectionId, label: item.modelId ? `${item.name} · ${item.modelId}` : item.name }))} onChange={setConnectionId} />}
          <label className="flex flex-col gap-1">
            <span className={candidateStyles.dialogHint}>生成要求（选填）</span>
            <Input.TextArea aria-label="生成要求（选填）" value={instruction} onChange={event => setInstruction(event.target.value)} autoSize={{ minRows: 3, maxRows: 8 }} placeholder="补充本次生成需要关注的内容" />
          </label>
        </section>
      </div>
    </Modal> : null}
    {uiInputsOpen && kind === 'ui' && stage.stage === 'ui_surface' ? <UiGenerationInputsModal
      requirementId={requirementId} sourceOptions={uiSourceOptions ?? { loading: false }}
      busy={loading} onOpenProfile={onOpenProfile} onClose={() => setUiInputsOpen(false)}
      onSubmit={inputs => operation.mutateAsync(() => executeRun(inputs, pendingModel ?? undefined))} /> : null}
  </>
}
