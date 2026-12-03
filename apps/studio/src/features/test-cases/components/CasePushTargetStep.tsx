import { InfoCircleOutlined, RightOutlined } from '@ant-design/icons'
import { Alert, Form, InputNumber, Select } from 'antd'
import { cx } from '@/shared/utils/cx'
import type { CasePushTargetState } from '../hooks/useCasePushTarget'
import type { CasePushFlowState } from '../hooks/useCasePushWorkflow'
import {
  pushMetaTextClass,
  pushRailClass,
  pushRailDotClass,
  pushRailFieldsClass,
  pushRailLabelClass,
  pushRailNoteClass,
  pushRailNoteIconClass,
  pushRailSectionClass,
  pushRailSourceClass,
  pushRailStrongClass,
  pushWorkspaceClass,
} from './casePushClasses'

export function CasePushTargetStep({ target, flow, count, sourceLabel }: {
  target: CasePushTargetState
  flow: CasePushFlowState
  count: number
  sourceLabel: string
}) {
  const { form, zentao, executionOptions, storyOptions, values } = target
  return <div className={pushWorkspaceClass}>
    <aside className={pushRailClass}>
      <section>
        <p className={pushRailLabelClass}>本次导入</p>
        <div className="mt-1.5 flex items-baseline gap-2">
          <strong className="text-[44px] font-semibold leading-none tracking-[-0.03em] tabular-nums text-[var(--srf-text)]">{count}</strong>
          <span className="text-[13px] text-[var(--srf-text-muted)]">条用例</span>
        </div>
        <p className="mt-2.5 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">来源 <b className={pushRailSourceClass}>{sourceLabel}</b></p>
        <p className="mt-0.5 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">项目 <b className={pushRailSourceClass}>{target.project?.name ?? '当前项目'}</b></p>
      </section>
      <section className={pushRailSectionClass}>
        <p className="m-0 flex items-center gap-2 text-[12px] font-semibold tracking-[0.04em] text-[var(--srf-text-muted)]">
          禅道连接
          {zentao.binding && <span className="tone-green ml-auto inline-flex items-center gap-1.5 text-[12px] font-medium tracking-normal text-[var(--srf-tone-text)]">
            <i className={pushRailDotClass} aria-hidden="true" />已绑定
          </span>}
        </p>
        <dl className={pushRailFieldsClass}>
          <div className="grid grid-cols-[44px_minmax(0,1fr)] gap-2.5 py-2 text-[13px] leading-[20px]">
            <dt className={pushMetaTextClass}>实例</dt>
            <dd className="m-0 min-w-0 truncate text-[var(--srf-text-secondary)]">{zentao.remoteProjectId ? `禅道项目 #${zentao.remoteProjectId}` : '尚未绑定'}</dd>
          </div>
          <div className="grid grid-cols-[44px_minmax(0,1fr)] gap-2.5 py-2 text-[13px] leading-[20px]">
            <dt className={pushMetaTextClass}>项目</dt>
            <dd className="m-0 min-w-0 truncate text-[var(--srf-text-secondary)]">{target.project?.name ?? '当前项目'}</dd>
          </div>
        </dl>
      </section>
      <div className={pushRailNoteClass}>
        <InfoCircleOutlined className={pushRailNoteIconClass} />
        <p className="m-0"><strong className={pushRailStrongClass}>先预览，再写入。</strong>选择目标只读取远端候选，不会创建或修改禅道用例。</p>
      </div>
    </aside>

    <section className="min-h-0 overflow-y-auto px-5 py-5 max-narrow:px-4">
      <div className="max-w-[620px]">
        <div className="mb-4 hidden items-center justify-between gap-3 rounded-[10px] border border-[var(--srf-card-border)] bg-[var(--srf-hover)] px-3 py-2 text-[12px] text-[var(--srf-text-muted)] max-narrow:flex">
          <span><b className="text-[15px] font-semibold text-[var(--srf-text)]">{count}</b> 条用例</span>
          <span className="truncate">{sourceLabel}</span>
        </div>
        <h3 className="m-0 text-[16px] font-semibold leading-[24px] tracking-[-0.01em] text-[var(--srf-text)]">选择写入位置</h3>
        <p className="mt-1 mb-4 max-w-[62ch] text-[13px] leading-[20px] text-[var(--srf-text-secondary)]">用例会写入所选执行，并归属到所选需求下。切换执行后需要重新选择需求。</p>
        {!zentao.bindingsQuery.isLoading && !zentao.binding && <Alert showIcon type="info" title="当前项目尚未绑定禅道项目，请先在项目设置中完成禅道绑定" />}
        <Form
          form={form}
          layout="vertical"
          initialValues={values ?? { productId: 1, moduleId: 0 }}
          onFinish={flow.actions.loadPreview}
          onFinishFailed={({ errorFields }) => {
            if (errorFields.some(field => field.name[0] === 'productId' || field.name[0] === 'moduleId')) target.setAdvancedOpen(true)
          }}
        >
          <div className="grid gap-4 rounded-[12px] border border-[var(--srf-card-border)] bg-[var(--srf-card)] p-4">
            <Form.Item name="executionId" label="禅道执行" extra="用例将写入该执行；后续可在禅道执行中查看。" rules={[{ required: true, type: 'number', message: '请选择禅道执行' }]} className="mb-0">
              <Select
                aria-label="禅道执行"
                placeholder="选择禅道执行"
                loading={zentao.executionsQuery.isLoading}
                options={executionOptions}
                disabled={flow.busy || !zentao.binding}
                showSearch
                optionFilterProp="label"
                onChange={() => form.setFieldValue('storyId', undefined)}
              />
            </Form.Item>
            <Form.Item name="storyId" label="禅道需求" extra="仅显示与所选执行关联的需求。" rules={[{ required: true, type: 'number', message: '请选择禅道需求' }]} className="mb-0">
              <Select
                aria-label="禅道需求"
                placeholder="选择禅道需求"
                loading={zentao.storiesQuery.isLoading}
                options={storyOptions}
                disabled={flow.busy || !target.watchedExecution}
                showSearch
                optionFilterProp="label"
              />
            </Form.Item>
            <div className="border-t border-[var(--srf-divider)] pt-3">
              <button
                type="button"
                aria-expanded={target.advancedOpen}
                onClick={() => target.setAdvancedOpen(current => !current)}
                className="flex min-h-7 w-full items-center gap-1.5 border-0 bg-transparent p-0 text-left text-[12px] font-medium text-[var(--srf-text-secondary)]"
              >
                <RightOutlined className={cx('text-[12px] transition-transform', target.advancedOpen && 'rotate-90')} />
                <span>产品与模块</span>
                <span className="ml-1 font-normal text-[var(--srf-text-muted)]">产品 #{target.productIdValue} · 模块 #{target.moduleIdValue}</span>
                <span className="ml-auto text-[12px] font-normal text-[var(--srf-text-muted)] max-narrow-sm:hidden">通常无需修改</span>
              </button>
              <div className={target.advancedOpen ? 'mt-3' : 'hidden'}>
                <div className="grid grid-cols-2 gap-3">
                  <Form.Item name="productId" label="产品 ID" className="mb-0" rules={[{ required: true, type: 'number', min: 1, message: '请输入大于 0 的产品 ID' }]}>
                    <InputNumber className="w-full" min={1} precision={0} disabled={flow.busy} />
                  </Form.Item>
                  <Form.Item name="moduleId" label="模块 ID" className="mb-0">
                    <InputNumber className="w-full" min={0} precision={0} disabled={flow.busy} />
                  </Form.Item>
                </div>
                <p className="mt-1.5 mb-0 text-[12px] leading-[18px] text-[var(--srf-text-secondary)]">一般保持默认；仅当禅道产品或模块映射特殊时再调整。</p>
              </div>
            </div>
          </div>
        </Form>
        <div className="mt-3.5 flex max-w-[620px] gap-2.5 rounded-[10px] border border-[var(--srf-card-border)] bg-[var(--srf-hover)] p-3 text-[12px] leading-[18px] text-[var(--srf-text-muted)]">
          <InfoCircleOutlined className={pushRailNoteIconClass} />
          <p className="m-0">同名用例不会自动覆盖。预览时会列出远端候选，可逐条选择新建或绑定。</p>
        </div>
      </div>
    </section>
  </div>
}
