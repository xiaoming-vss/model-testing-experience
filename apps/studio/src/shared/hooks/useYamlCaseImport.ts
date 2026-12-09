import { useMutation } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { isYamlFileName, type CaseImportMode } from '@/shared/utils/caseImport'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'

export type YamlImportPayload = { file: Blob; filename: string }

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
  onUpload: (payload: YamlImportPayload) => Promise<TResult>
  onSuccess: (result: TResult) => void
  onError?: (error: unknown) => void
}) {
  const [caseImportModalOpen, setCaseImportModalOpen] = useState(false)
  const [caseImportMode, setCaseImportMode] = useState<CaseImportMode>('upload')
  const [importYamlFile, setImportYamlFile] = useState<File | null>(null)
  const [importYamlText, setImportYamlText] = useState('')

  function resetImportState() {
    setCaseImportModalOpen(false)
    setCaseImportMode('upload')
    setImportYamlFile(null)
    setImportYamlText('')
  }

  useEffect(() => {
    resetImportState()
  }, [targetId])

  const importMutation = useMutation({
    mutationFn: (payload: YamlImportPayload) => onUpload(payload),
    onSuccess: (result) => {
      resetImportState()
      onSuccess(result)
    },
    onError: (error) => {
      if (onError) onError(error)
      else message.error(getErrorMessage(error))
    },
  })

  function openCaseImportModal() {
    setCaseImportModalOpen(true)
  }

  function closeCaseImportModal() {
    if (importMutation.isPending) return
    resetImportState()
  }

  function submitCaseImport() {
    if (!targetId) return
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
    importMutation.mutate(built.payload)
  }

  return {
    caseImportModalOpen,
    setCaseImportModalOpen,
    caseImportMode,
    setCaseImportMode,
    importYamlFile,
    setImportYamlFile,
    importYamlText,
    setImportYamlText,
    importMutation,
    openCaseImportModal,
    closeCaseImportModal,
    submitCaseImport,
  } as const
}
