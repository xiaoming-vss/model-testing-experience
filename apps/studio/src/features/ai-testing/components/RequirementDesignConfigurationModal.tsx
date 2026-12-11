import { Alert, Form, Modal } from 'antd'
import { useState } from 'react'
import { requirementDesignApi, type RequirementDesignKind } from '../api/requirementDesign.api'
import { getErrorMessage } from '@/utils/format'
import { randomId } from '@/shared/utils/crypto'

export type GenericRequirementDesignKind = Exclude<RequirementDesignKind, 'api'>

export function RequirementDesignConfigurationModal({
  requirementId,
  kind,
  initialTaskId,
  readOnly = false,
  onClose,
  onSaved,
}: {
  requirementId: string
  kind: GenericRequirementDesignKind
  initialTaskId?: string
  readOnly?: boolean
  onClose: () => void
  onSaved: (taskId: string) => void
}) {
  const [requestId] = useState(() => randomId())
  const [taskId] = useState(initialTaskId || 'new')
  const [createdTaskId, setCreatedTaskId] = useState<string>()
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState<unknown>()

  async function save() {
    setSaving(true)
    setError(undefined)
    try {
      const configured = await requirementDesignApi.configure(requirementId, kind, {
        requestId,
        taskId: createdTaskId ?? (taskId === 'new' ? undefined : taskId),
        newConfiguration: false,
      })
      const id = configured.taskId!
      setCreatedTaskId(id)
      onSaved(id)
    } catch (reason) {
      setError(reason)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Modal
      open
      centered
      title="生成设置"
      onCancel={() => {
        if (!saving) onClose()
      }}
      onOk={() => void save()}
      okText="保存设置"
      cancelText="取消"
      confirmLoading={saving}
      footer={readOnly ? null : undefined}
      mask={{ closable: false }}
      width={680}
    >
      <Form layout="vertical">
        {error ? (
          <Alert showIcon type="error" title={getErrorMessage(error)} />
        ) : null}
        {kind === 'ui' ? (
          <Alert
            showIcon
            type="info"
            title="UI 生成来源由仓库画像提供"
            description="请在需求生成全景的 UI 测试分组中查看当前画像并选择前端仓库和 commit 模式。"
          />
        ) : null}
      </Form>
    </Modal>
  )
}
