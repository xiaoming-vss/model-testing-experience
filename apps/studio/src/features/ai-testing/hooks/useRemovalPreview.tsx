import { useCallback, useState } from 'react'
import { Modal } from 'antd'

export function useRemovalPreview() {
  const [preview, setPreview] = useState<{ title: string; impact: string[]; apply: () => void }>()
  const confirmRemoval = useCallback((title: string, impact: string[], apply: () => void) => setPreview({ title, impact, apply }), [])
  const dialog = preview && <Modal open title={preview.title} okText="确认删除" okButtonProps={{ danger: true }}
    cancelText="取消" onCancel={() => setPreview(undefined)} onOk={() => { preview.apply(); setPreview(undefined) }}>
    <div className="max-h-64 overflow-y-auto">
      {preview.impact.length ? preview.impact.map((text, i) => <p key={i}>{text}</p>) : '未关联验收条件或审核意见。'}
    </div>
  </Modal>
  return { confirmRemoval, dialog }
}
