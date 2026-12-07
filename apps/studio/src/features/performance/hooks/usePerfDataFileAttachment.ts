import { useState } from 'react'
import type { UploadProps } from 'antd'
import { uploadStoredFile } from '@/shared/api/files'
import type { TestDataVersion } from '@/shared/api/testData'
import { message } from '@/shared/utils/feedback'
import { api } from '@/services/api'
import { getErrorMessage } from '@/utils/format'
import type { PerfCase, PerfDataFile } from '../types'

export function usePerfDataFileAttachment({
  projectId, caseId, dataFiles, yaml, enabled, onSaved,
}: {
  projectId?: string
  caseId: string
  dataFiles: PerfDataFile[]
  yaml: string
  enabled: boolean
  onSaved: (updated: PerfCase) => void
}) {
  const [uploading, setUploading] = useState(false)

  async function attach(file: File | TestDataVersion, replaceFileId?: string) {
    if (!projectId || !caseId || !enabled || uploading) return
    const local = 'name' in file
    if (local && !/\.(csv|json)$/i.test(file.name)) {
      message.warning('数据文件仅支持 CSV / JSON')
      return
    }
    setUploading(true)
    try {
      const files = local
        ? { dataFileIds: [...dataFiles.map(item => item.fileId), await uploadStoredFile(projectId, file, 'perf_case_data')] }
        : { testDataFileId: file.fileId, replaceDataFileId: replaceFileId }
      onSaved(await api.updatePerfCase(caseId, { yaml, ...files }))
      message.success(local ? '数据文件已上传并关联' : `已关联 ${file.filename} · v${file.number}`)
    } catch (error) {
      message.error(getErrorMessage(error))
    } finally {
      setUploading(false)
    }
  }

  const uploadProps: UploadProps = {
    accept: '.csv,.json',
    showUploadList: false,
    multiple: false,
    disabled: uploading || !enabled,
    beforeUpload: file => { void attach(file); return false },
  }
  return { uploading, uploadProps, selectDataVersion: attach }
}
