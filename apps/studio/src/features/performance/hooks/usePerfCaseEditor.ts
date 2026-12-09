import { useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { UploadProps } from 'antd'
import { uploadStoredFile } from '@/shared/api/files'
import type { TestDataVersion } from '@/shared/api/testData'
import { api } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import type { PerfDataFile, PerfSuite, PerfSuiteCase, UpdatePerfCasePayload } from '../types'
import { readPerfCaseForm, updatePerfCaseInYaml, type PerfCaseFormValues } from '../utils/perfCaseForm'
import { getPerfDraftSession, subscribeToPerfDraftSession } from '../utils/perfDraftStore'

type Editor = {
  suiteId: string
  caseId: string
  session: ReturnType<typeof getPerfDraftSession>
  yaml: string
  form: PerfCaseFormValues | null
  dataFiles: PerfDataFile[]
}

type Write = { type: 'save' | 'attach' } | { type: 'remove'; fileId: string }

export function usePerfCaseEditor(suiteId: string, activeCase: PerfSuiteCase | undefined, canWrite: boolean) {
  const client = useQueryClient()
  const session = useSyncExternalStore(subscribeToPerfDraftSession, getPerfDraftSession)
  const [editor, setEditor] = useState<Editor | null>(null)
  const [pending, setPending] = useState(new Map<string, { session: typeof session; write: Write }>())
  const pendingRef = useRef(pending)
  const current = editor?.session === session && editor.suiteId === suiteId && editor.caseId === activeCase?.caseId ? editor : null

  useLayoutEffect(() => {
    if (!activeCase) {
      if (editor) setEditor(null)
      return
    }
    if (current) return
    const draft = session.get(activeCase.caseId)
    setEditor({
      suiteId, caseId: activeCase.caseId, session,
      yaml: draft?.yaml ?? activeCase.yaml,
      form: draft?.form ?? readPerfCaseForm(activeCase.yaml, { name: activeCase.name }),
      dataFiles: activeCase.dataFiles,
    })
  }, [activeCase, current, editor, session, suiteId])

  const pendingWrite = activeCase ? pending.get(activeCase.caseId) : undefined
  const write = pendingWrite?.session === session ? pendingWrite.write : undefined

  function applyForm(next: PerfCaseFormValues) {
    if (!current || !activeCase || session !== getPerfDraftSession()) return
    const yaml = updatePerfCaseInYaml(current.yaml, next)
    if (yaml === activeCase.yaml && next.name === activeCase.name) session.delete(current.caseId)
    else session.set(current.caseId, { yaml, form: next })
    setEditor({ ...current, yaml, form: next })
  }

  function resetCase() {
    if (!current || session !== getPerfDraftSession()) return
    session.delete(current.caseId)
    setEditor(null)
  }

  async function writeCase(operation: Write, payload: () => UpdatePerfCasePayload | Promise<UpdatePerfCasePayload>, success: string) {
    if (!current || !activeCase || !canWrite || session !== getPerfDraftSession()) return
    const { caseId } = current
    if (pendingRef.current.get(caseId)?.session === session) return
    const entry = { session, write: operation }
    const submittedDraft = session.get(caseId)
    pendingRef.current = new Map(pendingRef.current).set(caseId, entry)
    setPending(pendingRef.current)
    try {
      const changes = await payload()
      if (session !== getPerfDraftSession()) return
      const updated = await api.updatePerfCase(caseId, { yaml: current.yaml, ...changes })
      if (session !== getPerfDraftSession()) return
      if (updated.caseId !== caseId) throw new Error('回执的性能用例与提交的用例不一致')

      const queryKey = ['perfSuite', suiteId]
      void client.cancelQueries({ queryKey, exact: true })
      const cached = client.getQueryData<PerfSuite>(queryKey)?.cases.find(item => item.caseId === caseId)
      if (cached && cached.version > updated.version) return
      client.setQueryData<PerfSuite>(queryKey, suite => suite && {
        ...suite,
        cases: suite.cases.map(item => item.caseId === caseId ? {
          ...item, name: updated.name, yaml: updated.yaml, version: updated.version,
          dataFiles: updated.dataFiles, updatedAt: updated.updatedAt,
        } : item),
      })
      void client.invalidateQueries({ queryKey: ['perfSuites', activeCase.projectId] })

      if (session.get(caseId) === submittedDraft && (operation.type === 'save' || submittedDraft?.form.name === updated.name)) {
        session.delete(caseId)
      }
      setEditor(latest => {
        // Every edit and hydration creates a new version, including reopening the same case.
        if (latest !== current) return latest
        const form = operation.type === 'save' ? readPerfCaseForm(updated.yaml, { name: updated.name }) : current.form
        return { ...current, form, yaml: updated.yaml, dataFiles: updated.dataFiles }
      })
      message.success(success)
    } catch (error) {
      if (session === getPerfDraftSession()) message.error(getErrorMessage(error))
    } finally {
      if (pendingRef.current.get(caseId) === entry) {
        const next = new Map(pendingRef.current)
        next.delete(caseId)
        pendingRef.current = next
        setPending(next)
      }
    }
  }

  function saveCase() {
    if (current?.form) {
      const name = current.form.name.trim()
      void writeCase({ type: 'save' }, () => ({ name }), '性能用例已保存')
    }
  }

  function removeFile(fileId: string) {
    if (!activeCase) return
    void writeCase({ type: 'remove', fileId }, () => ({
      dataFileIds: activeCase.dataFiles.filter(item => item.fileId !== fileId).map(item => item.fileId),
    }), '数据文件已移除')
  }

  function attach(file: File | TestDataVersion, replaceFileId?: string) {
    if (!activeCase) return
    if (!('name' in file)) {
      return writeCase({ type: 'attach' }, () => ({
        testDataFileId: file.fileId, replaceDataFileId: replaceFileId,
      }), `已关联 ${file.filename} · v${file.number}`)
    }
    if (!/\.(csv|json)$/i.test(file.name)) {
      message.warning('数据文件仅支持 CSV / JSON')
      return
    }
    return writeCase({ type: 'attach' }, async () => ({
      dataFileIds: [
        ...activeCase.dataFiles.map(item => item.fileId),
        await uploadStoredFile(activeCase.projectId, file, 'perf_case_data'),
      ],
    }), '数据文件已上传并关联')
  }

  const uploadProps: UploadProps = {
    accept: '.csv,.json',
    showUploadList: false,
    multiple: false,
    disabled: Boolean(write) || !canWrite || !current,
    beforeUpload: file => { void attach(file); return false },
  }
  const dirty = Boolean(current?.form && activeCase && (current.yaml !== activeCase.yaml || current.form.name !== activeCase.name))
  return { current, dirty, applyForm, resetCase, saveCase, removeFile, attach, uploadProps, write, session }
}
