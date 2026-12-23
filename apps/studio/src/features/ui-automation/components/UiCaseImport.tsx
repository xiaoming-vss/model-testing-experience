import { useState } from 'react'
import { Alert, Input, Modal } from 'antd'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { api } from '@/services/api'
import { refreshCoverage } from '@/domain/cases/utils/refreshCoverage'
import { getErrorMessage } from '@/utils/format'
import { message } from '@/shared/utils/feedback'

export function UiCaseImport({ projectId, close }: { projectId: string; close: () => void }) {
  const [file, setFile] = useState<File>()
  const [content, setContent] = useState('')
  const client = useQueryClient()
  const upload = useMutation({
    mutationFn: () => api.importProjectUiCases(projectId, file ?? new Blob([content]), file?.name ?? (/^\s*(?:\[|\{)/.test(content) ? 'import.json' : 'import.yaml')),
    onSuccess: () => { void refreshCoverage(client); close(); message.success('已导入 UI 用例库') },
  })
  return <Modal open title="导入 UI 用例" onCancel={close} okText="导入" confirmLoading={upload.isPending}
    okButtonProps={{ disabled: !file && !content.trim() }} onOk={() => upload.mutate()}>
    <input type="file" aria-label="上传 YAML 或 JSON" accept=".yaml,.yml,.json" onChange={event => setFile(event.target.files?.[0])} />
    <Input.TextArea className="mt-3" rows={10} disabled={Boolean(file)} placeholder="或粘贴 YAML / JSON 内容"
      value={content} onChange={event => setContent(event.target.value)} />
    {upload.error && <Alert type="error" title={getErrorMessage(upload.error)} />}
  </Modal>
}
