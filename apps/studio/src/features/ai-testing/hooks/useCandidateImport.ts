import { buildGeneratedCasesModel } from '../utils/generatedCasesModel'
import { reviewSummary, type ReviewAction } from '../utils/functionChanges'
import type { FunctionReview } from '../api/generationCandidates.contract'
import { useMemo, useRef, useState, type RefObject } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { notify } from '@/shared/utils/toast'
import { generationCandidatesApi } from '../api/generationCandidates.api'
import type { CandidateChainKind, CurrentImportPreview, CurrentStage } from '../api/generationCandidates.contract'
import { rememberApiMatchImportRefs } from './apiMatchImportHistory'

export function useCandidateImport({requirementId,projectId,kind,stage,current,perform,idFor,pendingIds}: {
  requirementId: string; projectId: string; kind: CandidateChainKind; stage: string; current?: CurrentStage
  perform: (action: () => Promise<void>) => void
  idFor: (action:string, body:unknown) => string
  pendingIds: RefObject<Record<string,{key:string; id:string}>>
}) {
  const client = useQueryClient()
  const [files, setFiles] = useState<Record<string,string>>({})
  const [decisions, setDecisions] = useState<{ token: string; review: FunctionReview }>()
  const token = current?.currentToken ?? ''
  const entries = useMemo(() => kind === 'function' && stage === 'detailed_cases' && current?.content
    ? buildGeneratedCasesModel(current.content)?.entries : undefined, [current?.content, kind, stage])
  const review = entries && (current?.functionReview ?? (decisions?.token === token ? decisions.review : {}))
  const summary = entries && review && reviewSummary(entries, review)
  const binding = kind === 'perf' ? { perfFiles: files } : review ? { functionReview: review } : {}
  const [targetId, setTargetId] = useState('')
  const [uiCaseNames, setUiCaseNames] = useState<string[]>([])
  const [selectedCaseNames, setSelectedCaseNames] = useState<string[]>([])
  const destination = kind === 'ui' ? {
    ...(targetId && { appendToSuiteId: targetId }),
    ...(selectedCaseNames.length && { selectedCaseNames }),
  } : { targetId }
  const [preview, setPreview] = useState<CurrentImportPreview | null>(null)
  const [importOpen, setImportOpen] = useState(false)
  const importPreviewRequest = useRef(0)
  const onReview: ReviewAction = (keys, action) => {
    setDecisions(prev => ({ token, review: {
      ...(prev?.token === token ? prev.review : {}),
      ...Object.fromEntries(keys.map(key => [key, action])),
    } }))
    setPreview(null)
  }
  function openImport() {
    if (summary?.pending) return notify.warning({ title: '还有 ' + summary.pending + ' 条待审核', description: '请先确认或拒绝所有变更，可点击模块批量审核。' })
    if (summary && !summary.confirmed.length) return notify.warning({ title: '至少确认一条变更才能导入' })
    setPreview(null)
    setImportOpen(true)
    if (kind === 'function' || kind === 'ui') previewImport()
  }
  function closeImport() {
    importPreviewRequest.current += 1
    setImportOpen(false)
    setFiles({})
    if (kind === 'ui') {
      setTargetId('')
      setUiCaseNames([])
      setSelectedCaseNames([])
    }
    setPreview(null)
  }
  function changeImportTarget(value: string) {
    importPreviewRequest.current += 1
    setTargetId(value)
    setPreview(null)
  }
  function previewImport() {
    if (kind !== 'function' && kind !== 'ui' && !targetId) return
    const request = ++importPreviewRequest.current
    setPreview(null)
    perform(async () => {
      if (!current?.candidateId) throw new Error('请先采用要导入的内容')
      if (kind !== 'function' && kind !== 'ui' && !targetId) throw new Error('请先选择正式导入目标')
      const result = await generationCandidatesApi.previewImport(requirementId, kind, stage,
        { expectedCurrentToken: current.currentToken, ...destination, ...binding })
      if (request !== importPreviewRequest.current) return
      if (kind === 'ui' && !selectedCaseNames.length) setUiCaseNames(result.uiImportItems?.map(item => item.name) ?? [])
      setPreview(result)
    })
  }
  function importCurrent() {
    perform(async () => {
      if (!preview || preview.previewExpiresAt <= Math.floor(Date.now() / 1000) || preview.currentToken !== current?.currentToken) throw new Error('当前内容或预览已变化，请重新预览')
      const body = { expectedCurrentToken: preview.currentToken, expectedLineageHash: preview.fullLineageHash,
        previewToken: preview.previewToken, ...destination, ...binding, confirmOverwrite: preview.requiresConfirmation }
      try {
        const result = await generationCandidatesApi.importCurrent(requirementId, kind, stage, { ...body, requestId: idFor('import', body) })
        if (result.requiresConfirmation) throw new Error('导入目标已发生冲突，请重新预览')
        if (kind === 'api' && result.imported) rememberApiMatchImportRefs(client, requirementId, result.importRecords ?? [])
        if (kind === 'ui') {
          for (const key of ['uiCases', 'uiCase', 'uiCaseSummary', 'uiTestSuites', 'uiSuiteItems', 'caseLibraryCases']) {
            void client.invalidateQueries({ queryKey: [key] })
          }
          setTargetId('')
          setUiCaseNames([])
          setSelectedCaseNames([])
        }
        if (kind === 'perf') {
          void client.invalidateQueries({queryKey:['perfSuites',projectId]})
          void client.invalidateQueries({queryKey:['perfSuite',targetId]})
        }
        if (kind === 'function') {
          for (const key of ['caseLibraryCases', 'caseLibrarySuites', 'candidateWorkflow']) {
            void client.invalidateQueries({ queryKey: [key] })
          }
        }
        delete pendingIds.current.import
        importPreviewRequest.current += 1
        setPreview(null)
        setImportOpen(false)
        notify.success({ title: '已导入正式用例', description: summary ? summary.breakdown : `共 ${result.changedCaseIds.length} 条。` })
      } catch (error) {
        setPreview(null)
        throw error
      }
    })
  }
  function bindFile(key:string,id:string) {
    changeImportTarget(targetId)
    setFiles(old => ({...old,[key]:id}))
  }
  const uiSelection = {
    names: uiCaseNames,
    selected: selectedCaseNames,
    change: (names: string[]) => { changeImportTarget(targetId); setSelectedCaseNames(names) },
  }
  return {uiSelection,review,onReview,summary,openImport,closeImport,changeImportTarget,previewImport,importCurrent,importOpen,targetId,preview,setPreview,files,bindFile}
}
