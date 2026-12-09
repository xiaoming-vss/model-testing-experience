import { useMutation } from '@tanstack/react-query'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { isYamlFileName, type CaseImportMode } from '@/shared/utils/caseImport'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'

export type YamlImportPayload = { file: Blob; filename: string }

export type YamlImportRequest = YamlImportPayload & { targetId: string }

type YamlImportVariables = YamlImportRequest & {
  importId: number
  sessionId: number
}

export type YamlImportBuildResult =
  | { ok: true; payload: YamlImportPayload }
  | { ok: false; warning: string }

export function buildYamlImportPayload({
  mode,
  file,
  yamlText,
  generatedFileName,
}: {
  mode: CaseImportMode
  file: File | null
  yamlText: string
  generatedFileName: string
}): YamlImportBuildResult {
  if (mode === 'upload') {
    if (!file) return { ok: false, warning: '请上传 YAML 文件' }
    if (!isYamlFileName(file.name)) return { ok: false, warning: '仅支持 .yaml 或 .yml 文件' }
    return { ok: true, payload: { file, filename: file.name } }
  }

  const yamlContent = yamlText.trim()
  if (!yamlContent) return { ok: false, warning: '请输入 YAML 内容' }
  return {
    ok: true,
    payload: {
      file: new File([yamlContent], generatedFileName, { type: 'application/x-yaml' }),
      filename: generatedFileName,
    },
  }
}

export function useYamlCaseImport<TResult>({
  targetId,
  generatedFileName,
  onUpload,
  onSuccess,
  onError,
}: {
  targetId: string
  generatedFileName: string
  onUpload: (payload: YamlImportRequest) => Promise<TResult>
  onSuccess: (result: TResult, context: { targetId: string }) => void
  onError?: (error: unknown, context: { targetId: string }) => void
}) {
  const [caseImportModalOpen, setCaseImportModalOpen] = useState(false)
  const [caseImportMode, setCaseImportMode] = useState<CaseImportMode>('upload')
  const [importYamlFile, setImportYamlFile] = useState<File | null>(null)
  const [importYamlText, setImportYamlText] = useState('')
  const [sessionId, setSessionId] = useState(0)
  const [pendingImports, setPendingImports] = useState<Array<{ id: number; targetId: string; sessionId: number }>>([])
  const pendingImportIdRef = useRef(0)
  const formSessionRef = useRef({ targetId, sessionId: 0, mounted: true })

  function resetImportState(nextTargetId: string) {
    const nextSessionId = formSessionRef.current.sessionId + 1
    formSessionRef.current = { targetId: nextTargetId, sessionId: nextSessionId, mounted: true }
    setSessionId(nextSessionId)
    setCaseImportModalOpen(false)
    setCaseImportMode('upload')
    setImportYamlFile(null)
    setImportYamlText('')
  }

  useEffect(() => {
    formSessionRef.current.mounted = true
    return () => {
      formSessionRef.current.mounted = false
      formSessionRef.current.sessionId += 1
    }
  }, [])

  useLayoutEffect(() => {
    resetImportState(targetId)
  }, [targetId])

  const importMutation = useMutation({
    mutationFn: ({ targetId: submittedTargetId, file, filename }: YamlImportVariables) =>
      onUpload({ targetId: submittedTargetId, file, filename }),
    onMutate: (variables) => {
      setPendingImports((previous) => [
        ...previous,
        { id: variables.importId, targetId: variables.targetId, sessionId: variables.sessionId },
      ])
    },
    onSuccess: (result, variables) => {
      const current = formSessionRef.current
      if (current.mounted && current.targetId === variables.targetId && current.sessionId === variables.sessionId) {
        resetImportState(current.targetId)
      }
      onSuccess(result, { targetId: variables.targetId })
    },
    onError: (error, variables) => {
      if (onError) onError(error, { targetId: variables.targetId })
      else message.error(getErrorMessage(error))
    },
    onSettled: (_data, _error, variables) => {
      setPendingImports((previous) => previous.filter((item) => item.id !== variables.importId))
    },
  })

  const isImporting = pendingImports.some(
    (item) => item.targetId === targetId && item.sessionId === sessionId,
  )

  function openCaseImportModal() {
    const nextSessionId = formSessionRef.current.sessionId + 1
    formSessionRef.current = { targetId, sessionId: nextSessionId, mounted: true }
    setSessionId(nextSessionId)
    setCaseImportModalOpen(true)
  }

  function closeCaseImportModal() {
    if (isImporting) return
    resetImportState(targetId)
  }

  function submitCaseImport() {
    if (!targetId || isImporting) return
    const built = buildYamlImportPayload({
      mode: caseImportMode,
      file: importYamlFile,
      yamlText: importYamlText,
      generatedFileName,
    })
    if (!built.ok) {
      message.warning(built.warning)
      return
    }
    importMutation.mutate({
      ...built.payload,
      targetId,
      importId: ++pendingImportIdRef.current,
      sessionId: formSessionRef.current.sessionId,
    })
  }

  return {
    caseImportModalOpen,
    caseImportMode,
    setCaseImportMode,
    importYamlFile,
    setImportYamlFile,
    importYamlText,
    setImportYamlText,
    isImporting,
    openCaseImportModal,
    closeCaseImportModal,
    submitCaseImport,
  } as const
}
