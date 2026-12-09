import { CloseOutlined } from '@ant-design/icons'
import { Alert, Button, Drawer } from 'antd'
import type { ReactNode } from 'react'
import type { DependencyGap, DependencyRelation, DependencyScenario } from '../api/apiDependency.contract'
import type { DependencyFieldEditor } from '../hooks/useDependencyFieldDraft'
import type { GraphSelection } from './ApiDependencyCanvas'
import { ApiDependencyEdgeInspector, ApiDependencyStepInspector } from './ApiDependencyInspector'
import { matchHeadingClass } from './apiMatchLayout'
import styles from '../styles/interface-config-workspace.module.css'

type InspectorProps = {
  scenarioId?: string
  scene: DependencyScenario
  selection?: GraphSelection
  members?: DependencyRelation[]
  chosenStep?: DependencyScenario['steps'][number]
  gaps: DependencyGap[]
  stale: boolean
  canEdit: boolean
  canRemove: boolean
  editor: DependencyFieldEditor
  leaveFields: () => boolean
  label: (id: string) => { title: string; caption: string }
  onDiscardFields: () => void
  onUpdate: (scene: DependencyScenario) => void
  onRemove: (selection: GraphSelection) => void
  onReconnect: (end: 'source' | 'target') => void
  onRemoveInterface: (interfaceId: string) => void
  onSelectRelation: (id: string) => void
}

export function ScenarioInspector({ scenarioId, scene, selection, members, chosenStep, gaps, stale, canEdit, canRemove, editor, leaveFields, label,
  onDiscardFields, onUpdate, onRemove, onReconnect, onRemoveInterface, onSelectRelation }: InspectorProps) {
  return <div className="min-w-0 [overflow-wrap:anywhere]">
    {editor.conflict && <Alert type="warning" showIcon className="mb-3" title="依赖图版本或所选关系已更新"
      description={<div className="space-y-2">
        <p>原版本的字段文本已保留。{stale ? '已应用的图草稿可单独放弃。' : '放弃字段修改后可查看最新版本。'}</p>
        <Button size="small" onClick={onDiscardFields}>放弃字段修改</Button>
      </div>} />}
    {members ? <ApiDependencyEdgeInspector key={`${scenarioId}:${selection!.id}`} scenario={scene} members={members} gaps={gaps} label={label}
      editor={editor} leaveFields={leaveFields}
      editable={canEdit} onChange={onUpdate} onReconnect={onReconnect} />
      : chosenStep ? <>
        <ApiDependencyStepInspector key={`${scenarioId}:${chosenStep.stepId}`} scenario={scene} stepId={chosenStep.stepId}
          editor={editor} leaveFields={leaveFields}
          label={label} onSelectRelation={onSelectRelation} editable={canEdit} onChange={onUpdate} onDelete={() => onRemove({ type: 'step', id: chosenStep.stepId })} />
        {canRemove && <div className="mt-3 border-t border-(--srf-card-border) pt-3">
          <Button size="small" danger aria-label={`从配置移除接口 ${label(chosenStep.interfaceId).title}`}
            onClick={() => onRemoveInterface(chosenStep.interfaceId)}>从配置移除接口</Button>
          <p className="m-0 mt-1 text-xs text-(--srf-text-secondary)">
            配置级移除：该接口会从选集移除，并清理所有场景中引用它的步骤、连线和场景输入；「移除步骤」只改当前场景。
          </p>
        </div>}
      </>
        : null}
  </div>
}

export function InspectorDock({ narrow, open, onClose, children }: {
  narrow: boolean
  open: boolean
  onClose: () => void
  children: ReactNode
}) {
  if (narrow) return <Drawer open={open} placement="bottom" size="74vh" title="关系配置" onClose={onClose}
    className={`tp-surface api-dependency-inspector-drawer ${styles.surface}`}>{children}</Drawer>
  if (!open) return null
  return <aside aria-label="关系配置" className={`${styles.inspector} ${styles.surface} absolute inset-y-0 right-0 z-10 flex w-[min(22rem,54%)] flex-col border-l border-(--srf-card-border) bg-(--srf-card)`}>
    <header className="flex items-center justify-between border-b border-(--srf-card-border) p-3">
      <h3 className={`${matchHeadingClass} text-sm leading-6`}>关系配置</h3>
      <Button type="text" size="small" icon={<CloseOutlined />} aria-label="关闭关系配置" onClick={onClose} />
    </header>
    <div className="min-h-0 overflow-auto p-3">{children}</div>
  </aside>
}
