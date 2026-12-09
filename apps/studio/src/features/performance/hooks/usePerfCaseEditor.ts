import { useSyncExternalStore } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import type { UploadProps } from 'antd'
import { uploadStoredFile } from '@/shared/api/files'
import type { TestDataVersion } from '@/shared/api/testData'
import { api } from '@/services/api'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import type { PerfSuite, PerfSuiteCase, UpdatePerfCasePayload } from '../types'
import { readPerfCaseBaseline } from '../utils/rebasePerfCaseDraft'
import { usePerfCaseEditorState } from './usePerfCaseEditorState'
import { beginPerfCaseWrite, getPerfCaseWrite, getPerfDraftSession, hasPerfCaseWriteLock, subscribeToPerfDraftSession, type PerfCaseWrite } from '../utils/perfDraftStore'

export function usePerfCaseEditor(suiteId: string, activeCase: PerfSuiteCase | undefined, canWrite: boolean) {
  const client = useQueryClient()
  const { current, setEditor, session, applyForm, resetCase, dirty, baselineBlocked, baselineRefresh } =
    usePerfCaseEditorState(suiteId, activeCase, canWrite)
  const write = useSyncExternalStore(subscribeToPerfDraftSession, () => activeCase && getPerfCaseWrite(activeCase.caseId))
  const locked = useSyncExternalStore(subscribeToPerfDraftSession, () => Boolean(activeCase && hasPerfCaseWriteLock(activeCase.caseId)))
  const writeBlocked = locked || baselineBlocked || Boolean(current?.draftConflict)

  async function writeCase(operation: PerfCaseWrite, payload: (caseRecord: PerfSuiteCase) => UpdatePerfCasePayload | Promise<UpdatePerfCasePayload>, success: string) {
    if (!current || !activeCase || !canWrite || current.draftConflict || session !== getPerfDraftSession()) return
    const { caseId } = current
    const lock = beginPerfCaseWrite(caseId, operation)
    if (!lock) return
    const submittedDraft = session.get(caseId)
    try {
      const queryKey = ['perfSuite', suiteId]
      const savedCase = client.getQueryData<PerfSuite>(queryKey)?.cases.find(item => item.caseId === caseId) ?? activeCase
      const changes = await payload(savedCase)
      if (session !== getPerfDraftSession()) return
      lock.markDispatched()
      const updated = await api.updatePerfCase(caseId, { yaml: current.yaml, ...changes })
      if (session !== getPerfDraftSession()) return
      if (updated.caseId !== caseId) throw new Error('回执的性能用例与提交的用例不一致')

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
        const baseline = readPerfCaseBaseline(updated)
        const form = operation.type === 'save' ? baseline.form : current.form
        return { ...current, baseline, form, yaml: updated.yaml }
      })
      message.success(success)
    } catch (error) {
      if (session === getPerfDraftSession()) message.error(getErrorMessage(error))
    } finally {
      lock.release()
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
    void writeCase({ type: 'remove', fileId }, savedCase => ({
      dataFileIds: savedCase.dataFiles.filter(item => item.fileId !== fileId).map(item => item.fileId),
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
    return writeCase({ type: 'attach' }, async savedCase => ({
      dataFileIds: [
        ...savedCase.dataFiles.map(item => item.fileId),
        await uploadStoredFile(activeCase.projectId, file, 'perf_case_data'),
      ],
    }), '数据文件已上传并关联')
  }

  const uploadProps: UploadProps = {
    accept: '.csv,.json',
    showUploadList: false,
    multiple: false,
    disabled: writeBlocked || !canWrite || !current,
    beforeUpload: file => { void attach(file); return false },
  }
  return { current, dirty, applyForm, resetCase, saveCase, removeFile, attach, uploadProps, write, writeBlocked, session, baselineRefresh }
}
