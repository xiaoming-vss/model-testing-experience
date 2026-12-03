import { CloudUploadOutlined } from '@ant-design/icons'
import { ProjectActionModal } from '@/domain/projects/components/ProjectActionModal'
import { cx } from '@/shared/utils/cx'
import type { CasePushTargetState } from '../hooks/useCasePushTarget'
import type { CasePushFlowState } from '../hooks/useCasePushWorkflow'
import caseLibraryStyles from '../styles/case-library.module.css'
import { CasePushPreviewStep } from './CasePushPreviewStep'
import { CasePushResultStep } from './CasePushResultStep'
import { CasePushTargetStep } from './CasePushTargetStep'
import { StepRail } from './casePushUi'

export function CasePushDialog({ target, flow, projectId, count, sourceLabel, onClose }: {
  target: CasePushTargetState
  flow: CasePushFlowState
  projectId: string
  count: number
  sourceLabel: string
  onClose: () => void
}) {
  const subtitle = flow.step === 1
    ? `本次选择 ${count} 条用例 · 来源：${sourceLabel}`
    : flow.step === 2
      ? `核对 ${count} 条用例的推送方式，确认后写入禅道`
      : '推送结果与远端用例编号'
  const modalTitle = <div className="min-w-0">
    <div className="flex min-w-0 items-center gap-2.5">
      <span className="grid h-9 w-9 flex-none place-items-center rounded-[9px] border border-[var(--srf-accent-border)] bg-[var(--srf-accent-soft)] text-[var(--srf-accent)]"><CloudUploadOutlined className="text-[18px]" /></span>
      <span className="flex-none text-[20px] font-semibold leading-7 tracking-[-0.01em] text-[var(--srf-text)]">导入到禅道</span>
      <span className="inline-flex h-[22px] min-w-0 items-center gap-1.5 rounded-full border border-[var(--srf-card-border)] bg-[var(--srf-hover)] px-2 text-[12px] font-medium leading-[18px] text-[var(--srf-text-muted)]">
        <i className="h-1.5 w-1.5 flex-none rounded-full bg-[var(--srf-accent)]" aria-hidden="true" /><span className="truncate">{count} 条 · {sourceLabel}</span>
      </span>
    </div>
    <p title={sourceLabel} className="mt-1 truncate text-[13px] font-normal leading-[20px] text-[var(--srf-text-secondary)]">{subtitle}</p>
  </div>
  return <ProjectActionModal
    open
    action="execute"
    projectId={projectId}
    title={modalTitle}
    width={1120}
    rootClassName={cx(caseLibraryStyles.root, 'tp-surface')}
    style={{ maxWidth: 'calc(100vw - 32px)' }}
    classNames={{
      container: 'flex h-[min(860px,calc(100vh-40px))] max-h-[calc(100vh-40px)] flex-col overflow-hidden',
      body: 'min-h-0 flex flex-1 flex-col overflow-hidden p-0',
      footer: 'flex flex-wrap items-center justify-end gap-2',
    }}
    cancelText="关闭"
    onCancel={() => { if (!flow.busy) onClose() }}
    okText={flow.actionLabel}
    confirmLoading={flow.busy}
    okButtonProps={{ 'aria-label': flow.actionLabel, disabled: flow.okDisabled }}
    onOk={() => {
      if (flow.step === 1) target.form.submit()
      else if (flow.step === 2) flow.actions.submit()
      else onClose()
    }}
    mask={{ closable: false }}
    destroyOnHidden
  >
    <div className="flex min-h-0 w-full flex-1 flex-col">
      <StepRail step={flow.step} maxStep={flow.maxStep} busy={flow.busy} onSelect={flow.actions.selectStep} />
      <div className="min-h-0 flex-1 overflow-hidden">
        {flow.step === 1 && <CasePushTargetStep target={target} flow={flow} count={count} sourceLabel={sourceLabel} />}
        {flow.step === 2 && flow.items && <CasePushPreviewStep target={target} flow={flow} sourceLabel={sourceLabel} />}
        {flow.step === 3 && flow.items && <CasePushResultStep target={target} flow={flow} />}
      </div>
    </div>
  </ProjectActionModal>
}
