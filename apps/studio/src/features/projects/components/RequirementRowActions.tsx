import { Modal, Space } from 'antd'
import { getErrorMessage } from '@/utils/format'
import { message } from '@/shared/utils/feedback'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'

export function RequirementRowActions({ name, canWrite, deleting, onEdit, onCodeBind, onDelete }: {
  name: string; canWrite: boolean; deleting: boolean
  onEdit: () => void; onCodeBind: () => void; onDelete: () => Promise<unknown>
}) {
  const [modal, contextHolder] = Modal.useModal()
  const confirmDelete = () => modal.confirm({
    title: '确认删除该需求？', content: name, okText: '删除', cancelText: '取消', okButtonProps: { danger: true },
    onOk: async () => {
      try { await onDelete() }
      catch (error) { message.error(getErrorMessage(error)); throw error }
    },
  })
  return <Space size={8}>
    {contextHolder}
    <ProjectActionButton action="write" operation="edit" iconOnly aria-label="编辑需求" type="text" disabled={!canWrite} onClick={onEdit} />
    <ProjectActionButton action="write" operation="bind" iconOnly aria-label="关联软件仓库" type="text" disabled={!canWrite} onClick={onCodeBind} />
    <ProjectActionButton action="write" operation="delete" iconOnly aria-label="删除需求" type="text" disabled={!canWrite || deleting} loading={deleting} onClick={confirmDelete} />
  </Space>
}
