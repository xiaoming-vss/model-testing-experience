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

  async function attach(file: File | TestDataVersion) {
    if (!projectId || !caseId || !enabled || uploading) return
    const local = 'name' in file
    if (local && !/\.(csv|json)$/i.test(file.name)) {
      message.warning('数据文件仅支持 CSV / JSON')
      return
    }
    setUploading(true)
    try {
      const fileId = local ? await uploadStoredFile(projectId, file, 'perf_case_data') : file.fileId
      const remaining = local ? dataFiles : dataFiles.filter(item => item.filename !== file.filename)
      onSaved(await api.updatePerfCase(caseId, {
        yaml, dataFileIds: [...remaining.map(item => item.fileId), fileId],
      }))
      message.success(local ? '数据文件已上传并关联' : '测试文件版本已关联')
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
