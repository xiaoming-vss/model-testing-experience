import { buildGeneratedCasesModel } from '../utils/generatedCasesModel'
import { useEffect, useMemo, useRef, useState, type RefObject } from 'react'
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
  const [selectedFunctionKeys, setSelectedFunctionKeys] = useState<string[]>([])
  const importedKeys = useMemo(() => new Set(current?.importedFunctionKeys), [current?.importedFunctionKeys])
  const model = useMemo(() => kind === 'function' && stage === 'detailed_cases' && current?.content
    ? buildGeneratedCasesModel(current.content, 'all', importedKeys) : null, [current?.content, importedKeys, kind, stage])
  const pending = model?.entries.filter(entry => !entry.imported) ?? []
  const allImported = Boolean(model?.entries.length && !pending.length)
  const [targetId, setTargetId] = useState('')
  const [uiCaseNames, setUiCaseNames] = useState<string[]>([])
  const [selectedCaseNames, setSelectedCaseNames] = useState<string[]>([])
  function destination(keys: string[]) {
    if (kind === 'function') return { selectedFunctionKeys: keys }
    if (kind === 'perf') return { targetId, perfFiles: files }
    if (kind === 'ui') return {
      ...(targetId && { appendToSuiteId: targetId }),
      ...(selectedCaseNames.length && { selectedCaseNames }),
    }
    return { targetId }
  }
  const [preview, setPreview] = useState<CurrentImportPreview | null>(null)
  const [importOpen, setImportOpen] = useState(false)
  const importPreviewRequest = useRef(0)
  function invalidatePreview() {
    importPreviewRequest.current += 1
    setPreview(null)
  }
  useEffect(() => {
    if (kind !== 'function') return
    // A refreshed adopted version or another import can change the meaning of this batch.
    invalidatePreview()
    setImportOpen(false)
    setSelectedFunctionKeys([])
  }, [kind, model, current?.currentToken, current?.invalidatedAt])

  function changeFunctionKeys(keys: string[]) {
    invalidatePreview()
    setSelectedFunctionKeys(keys)
  }
  function openImport() {
    invalidatePreview()
    setImportOpen(true)
    if (kind === 'function') {
      const keys = pending.filter(entry => entry.changeType === 'new' || entry.changeType === 'reuse')
        .map(entry => entry.importKey)
      setSelectedFunctionKeys(keys)
      if (keys.length) previewImport(keys)
    } else if (kind === 'ui') previewImport()
  }
  function closeImport() {
    invalidatePreview()
    setImportOpen(false)
    setFiles({})
    if (kind === 'ui') {
      setTargetId('')
      setUiCaseNames([])
      setSelectedCaseNames([])
    }
  }
  function changeImportTarget(value: string) {
    invalidatePreview()
    setTargetId(value)
  }
  function previewImport(keys = selectedFunctionKeys) {
    if (kind === 'function' ? !keys.length : kind !== 'ui' && !targetId) return
    const request = ++importPreviewRequest.current
    setPreview(null)
    perform(async () => {
      if (!current?.candidateId) throw new Error('请先采用要导入的内容')
      let result: CurrentImportPreview
      try {
        result = await generationCandidatesApi.previewImport(requirementId, kind, stage,
          { expectedCurrentToken: current.currentToken, ...destination(keys) })
      } catch (error) {
        if (request === importPreviewRequest.current) throw error
        return
      }
      if (request !== importPreviewRequest.current) return
      if (kind === 'ui' && !selectedCaseNames.length) setUiCaseNames(result.uiImportItems?.map(item => item.name) ?? [])
      setPreview(result)
    })
  }
  function importCurrent() {
    perform(async () => {
      if (!preview || preview.previewExpiresAt <= Math.floor(Date.now() / 1000) || preview.currentToken !== current?.currentToken) throw new Error('当前内容或预览已变化，请重新预览')
      const body = { expectedCurrentToken: preview.currentToken, expectedLineageHash: preview.fullLineageHash,
        previewToken: preview.previewToken, ...destination(selectedFunctionKeys), confirmOverwrite: preview.requiresConfirmation }
      try {
        const result = await generationCandidatesApi.importCurrent(requirementId, kind, stage, { ...body, requestId: idFor('import', body) })
        if (result.requiresConfirmation) throw new Error('导入目标已发生冲突，请重新预览')
        if (kind === 'api' && result.imported) rememberApiMatchImportRefs(client, requirementId, result.importRecords ?? [])
        if (kind === 'ui') {
          for (const key of ['uiCases', 'uiCase', 'uiCaseSummary', 'uiTestSuites', 'uiSuiteItems', 'caseLibraryCases']) {
            void client.invalidateQueries({ queryKey: [key] })
          }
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
        closeImport()
        if (kind === 'function') {
          const remaining = pending.length - selectedFunctionKeys.length
          const suffix = remaining > 0 ? `，剩余 ${remaining} 条可继续分批导入` : ''
          notify.success({ title: `本批导入 ${selectedFunctionKeys.length} 条${suffix}` })
        } else notify.success({ title: '已导入正式用例', description: `共 ${result.changedCaseIds.length} 条。` })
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
  const functionSelection = model ? { model, selectedFunctionKeys, onChange: changeFunctionKeys } : undefined
  return {
    uiSelection, functionSelection, importedKeys, allImported, openImport, closeImport, changeImportTarget,
    previewImport: () => previewImport(), importCurrent, importOpen, targetId, preview, invalidatePreview, files, bindFile,
  }
}
