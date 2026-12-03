import { CloudUploadOutlined } from '@ant-design/icons'
import { Button } from 'antd'
import { ProjectActionModal } from '@/domain/projects/components/ProjectActionModal'
import { cx } from '@/shared/utils/cx'
import type { CasePushTargetState } from '../hooks/useCasePushTarget'
import type { CasePushFlowState } from '../hooks/useCasePushWorkflow'
import caseLibraryStyles from '../styles/case-library.module.css'
import { summarizeChoices } from '../utils/casePushModel'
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
  const result = flow.step === 3
  const stats = flow.step === 2 && flow.items ? summarizeChoices(flow.items, flow.choices) : null
  const footerHint = result ? '关闭后可在用例库查看回填的禅道用例编号。'
    : flow.step === 1 ? '预览只读取禅道候选用例。'
      : [
          stats?.missing ? `${stats.missing} 条同名用例待核对` : '',
          stats?.pending ? `${stats.pending} 条存在未决写入` : '',
        ].filter(Boolean).join('，')
  const modalTitle = result ? <div className="min-w-0">
    <div className="flex min-w-0 items-center gap-2.5">
      <span className="grid h-9 w-9 flex-none place-items-center rounded-[9px] border border-[var(--srf-accent-border)] bg-[var(--srf-accent-soft)] text-[var(--srf-accent)]"><CloudUploadOutlined className="text-[18px]" /></span>
      <span className="flex-none text-[20px] font-semibold leading-7 tracking-[-0.01em] text-[var(--srf-text)]">导入到禅道</span>
      <span className="inline-flex h-[22px] min-w-0 items-center gap-1.5 rounded-full border border-[var(--srf-card-border)] bg-[var(--srf-hover)] px-2 text-[12px] font-medium leading-[18px] text-[var(--srf-text-muted)] max-narrow-sm:hidden">
        <i className="h-1.5 w-1.5 flex-none rounded-full bg-[var(--srf-accent)]" aria-hidden="true" /><span className="truncate">{count} 条 · {sourceLabel}</span>
      </span>
    </div>
    <p className="mt-1 truncate text-[13px] font-normal leading-[20px] text-[var(--srf-text-secondary)]">推送结果与远端用例编号</p>
  </div> : <div className="flex min-w-0 items-center gap-3">
    <span className="grid size-10 flex-none place-items-center rounded-[var(--srf-radius-control)] bg-[var(--srf-accent-soft)] text-[var(--srf-accent)]"><CloudUploadOutlined aria-hidden="true" className="text-[18px]" /></span>
    <div className="min-w-0">
      <div className="text-xl font-semibold text-[var(--srf-text)]">导入到禅道</div>
      <p title={sourceLabel} className="m-0 truncate text-[13px] font-normal text-[var(--srf-text-secondary)]">{count} 条用例 · {sourceLabel}</p>
    </div>
  </div>
  return <ProjectActionModal
    open
    action="execute"
    projectId={projectId}
    title={modalTitle}
    width={result ? 1120 : 800}
    rootClassName={cx(caseLibraryStyles.root, 'tp-surface')}
    style={{ maxWidth: 'calc(100vw - 32px)' }}
    classNames={{
      container: cx(
        'flex max-h-[min(860px,calc(100dvh-40px))] flex-col overflow-hidden',
        result ? 'h-[min(860px,calc(100dvh-40px))]' : 'max-narrow-sm:p-3',
      ),
      header: 'shrink-0',
      body: 'min-h-0 flex flex-auto flex-col overflow-hidden p-0',
      footer: 'shrink-0',
    }}
    footer={(originNode, { OkBtn }) => <div className="flex w-full flex-wrap items-center justify-between gap-x-4 gap-y-2">
      {(footerHint || stats) && <p
        aria-live={stats ? 'polite' : undefined}
        className={cx(
          'm-0 text-left text-xs leading-[18px]',
          stats && footerHint ? 'tone-amber text-[var(--srf-tone-text)]' : 'text-[var(--srf-text-secondary)]',
          result && 'max-narrow-sm:hidden',
        )}
      >{footerHint || (flow.items?.length ? `${flow.items.length} 条用例已核对。` : '')}</p>}
      <div className="ml-auto flex flex-wrap items-center justify-end gap-2">
        {flow.step === 2 ? <><Button disabled={flow.busy} onClick={flow.actions.modifyTarget}>修改目标</Button><OkBtn /></> : originNode}
      </div>
    </div>}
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
    <StepRail step={flow.step} maxStep={flow.maxStep} busy={flow.busy} onSelect={flow.actions.selectStep} />
    {flow.step === 1 && <CasePushTargetStep target={target} flow={flow} />}
    {stats && <CasePushPreviewStep target={target} flow={flow} stats={stats} />}
    {result && flow.items && <div className="min-h-0 flex-1 overflow-hidden"><CasePushResultStep target={target} flow={flow} /></div>}
  </ProjectActionModal>
}
