import { downloadStoredFile } from '@/shared/api/files'
import { saveBlob } from '@/shared/utils/download'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import type { PerfDataFile } from '../types'

export async function downloadFile(file: PerfDataFile) {
  try {
    const { blob, filename } = await downloadStoredFile(file.fileId)
    saveBlob(blob, filename || file.filename)
  } catch (error) {
    message.error(getErrorMessage(error))
  }
}
