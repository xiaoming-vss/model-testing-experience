import { Alert } from 'antd'
import { ProjectActionModal } from '@/domain/projects/components/ProjectActionModal'
import { ListPagination } from '@/shared/components/ListPagination'
import { cx } from '@/shared/utils/cx'
import { tableFooterClass } from '@/shared/utils/surfaceClasses'
import type { CasePushTargetState } from '../hooks/useCasePushTarget'
import type { CasePushFlowState } from '../hooks/useCasePushWorkflow'
import caseLibraryStyles from '../styles/case-library.module.css'
import { CasePushPreviewStep, CasePushResultStep, CasePushTargetStep } from './CasePushSteps'
import { StepRail } from './casePushUi'

export function CasePushDialog({ target, flow, projectId, count, suiteName, onClose }: {
  target: CasePushTargetState
  flow: CasePushFlowState
  projectId: string
  count: number
  suiteName?: string
  onClose: () => void
}) {
  const subtitle = flow.step === 1
    ? `本次选择 ${count} 条用例 · 来源：测试集「${suiteName ?? '当前测试集'}」`
    : flow.step === 2
      ? `核对 ${count} 条用例的推送方式，确认后写入禅道`
      : '推送结果与远端用例编号'
  const modalTitle = <div className="min-w-0">
    <span className="block text-[15px] font-semibold leading-[22px] text-[var(--srf-text)]">导入到禅道</span>
    <span className="mt-0.5 block truncate text-[12px] font-normal leading-[18px] text-[var(--srf-text-secondary)]">{subtitle}</span>
  </div>
  return <ProjectActionModal
    open
    action="execute"
    projectId={projectId}
    title={modalTitle}
    width={960}
    rootClassName={cx(caseLibraryStyles.root, 'tp-surface')}
    style={{ maxWidth: 'calc(100vw - 32px)' }}
    classNames={{
      container: 'flex max-h-[calc(100vh-40px)] flex-col overflow-hidden',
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
      <div className="min-h-0 flex-1 overflow-y-auto px-6 py-5">
        {flow.error && <Alert showIcon type="error" title="操作未完成" description={flow.error} />}
        {flow.step === 1 && <CasePushTargetStep target={target} flow={flow} count={count} suiteName={suiteName} />}
        {flow.step === 2 && flow.items && <CasePushPreviewStep target={target} flow={flow} />}
        {flow.step === 3 && flow.items && <CasePushResultStep target={target} flow={flow} />}
      </div>
      {flow.items && <div className={`table-footer ${tableFooterClass}`}>
        <ListPagination
          current={flow.page}
          pageSize={flow.pageSize}
          total={flow.items.length}
          loading={flow.busy}
          onChange={(next, size) => { flow.setPage(next); flow.setPageSize(size) }}
        />
      </div>}
    </div>
  </ProjectActionModal>
}
