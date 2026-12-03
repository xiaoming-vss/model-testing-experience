import { RightOutlined } from '@ant-design/icons'
import { Alert, Form, InputNumber, Select } from 'antd'
import { Link } from 'react-router-dom'
import { cx } from '@/shared/utils/cx'
import { getErrorMessage } from '@/utils/format'
import type { CasePushTargetState } from '../hooks/useCasePushTarget'
import type { CasePushFlowState } from '../hooks/useCasePushWorkflow'
import { PushStatus } from './casePushUi'

export function CasePushTargetStep({ target, flow }: {
  target: CasePushTargetState
  flow: CasePushFlowState
}) {
  const { form, values, zentao, executionOptions, storyOptions } = target
  const { binding, bindingsQuery, executionsQuery, storiesQuery, remoteProjectId } = zentao
  const remoteProject = binding?.remoteNameSnapshot || (remoteProjectId ? `#${remoteProjectId}` : '')

  return <section aria-label="选择目标" className="min-h-0 overflow-y-auto overscroll-contain px-6 py-5 max-narrow-sm:px-4">
    <div className="mb-4 flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
      <h3 className="m-0 flex min-w-0 flex-wrap items-baseline gap-x-2 text-base font-semibold text-[var(--srf-text)]">
        禅道项目
        {remoteProject && <span className="min-w-0 [overflow-wrap:anywhere] text-[13px] font-medium text-[var(--srf-text-secondary)]">{remoteProject}</span>}
      </h3>
      {bindingsQuery.isLoading ? <PushStatus tone="neutral">正在读取项目绑定</PushStatus>
        : binding && <PushStatus tone="done">已绑定</PushStatus>}
    </div>
    <div className="grid gap-y-2">
      {bindingsQuery.isError
        ? <Alert showIcon type="error" title="无法读取禅道项目绑定" description={getErrorMessage(bindingsQuery.error)} />
        : !bindingsQuery.isLoading && !binding && <Alert showIcon type="info" title="当前项目尚未绑定禅道项目，请先在项目设置中完成禅道绑定" />}
      {executionsQuery.isError && <Alert showIcon type="error" title="无法读取禅道执行" description={<div className="flex flex-wrap items-center gap-2.5">{getErrorMessage(executionsQuery.error)}<Link className="font-medium text-[var(--srf-accent)]" to="/base-services?tab=mcp">去基础服务配置</Link></div>} />}
      {storiesQuery.isError && <Alert showIcon type="error" title="无法读取禅道需求" description={getErrorMessage(storiesQuery.error)} />}
      <Form
        form={form}
        layout="vertical"
        initialValues={values ?? { productId: 1, moduleId: 0 }}
        onFinish={flow.actions.loadPreview}
        onFinishFailed={({ errorFields }) => {
          if (errorFields.some(field => field.name[0] === 'productId' || field.name[0] === 'moduleId')) target.setAdvancedOpen(true)
        }}
      >
        <div className="grid grid-cols-[minmax(0,3fr)_minmax(0,4fr)] gap-3 max-narrow-sm:grid-cols-1">
          <Form.Item name="executionId" label="禅道执行" rules={[{ required: true, type: 'number', message: '请选择禅道执行' }]} className="mb-0">
            <Select
              aria-label="禅道执行"
              placeholder="选择禅道执行"
              loading={executionsQuery.isLoading}
              options={executionOptions}
              disabled={flow.busy || !binding}
              showSearch
              optionFilterProp="label"
              onChange={() => form.setFieldValue('storyId', undefined)}
            />
          </Form.Item>
          <Form.Item name="storyId" label="禅道需求" rules={[{ required: true, type: 'number', message: '请选择禅道需求' }]} className="mb-0">
            <Select
              aria-label="禅道需求"
              placeholder="选择当前执行下的需求"
              loading={storiesQuery.isLoading}
              options={storyOptions}
              disabled={flow.busy || !binding || !target.watchedExecution}
              showSearch
              optionFilterProp="label"
            />
          </Form.Item>
        </div>
        <p className="mt-2 mb-0 text-xs text-[var(--srf-text-secondary)]">切换执行后，需要重新选择需求。</p>
        <div className="mt-4 rounded-[var(--srf-radius-control)] border border-[var(--srf-card-border)] bg-[var(--srf-hover)]">
          <button
            type="button"
            aria-expanded={target.advancedOpen}
            onClick={() => target.setAdvancedOpen(current => !current)}
            className="flex min-h-10 w-full cursor-pointer flex-wrap items-center gap-x-2 gap-y-1 border-0 bg-transparent px-3 py-2 text-left text-[13px] text-[var(--srf-text)]"
          >
            <RightOutlined aria-hidden="true" className={cx('text-xs transition-transform', target.advancedOpen && 'rotate-90')} />
            <span className="font-semibold">产品与模块</span>
            <span className="ml-auto text-xs text-[var(--srf-text-secondary)]">产品 #{target.productIdValue} · 模块 #{target.moduleIdValue}</span>
          </button>
          <div className={target.advancedOpen ? 'px-3 pb-3' : 'hidden'}>
            <div className="grid grid-cols-2 gap-3">
              <Form.Item name="productId" label="产品 ID" className="mb-0" rules={[{ required: true, type: 'number', min: 1, message: '请输入大于 0 的产品 ID' }]}>
                <InputNumber className="w-full" min={1} precision={0} disabled={flow.busy} />
              </Form.Item>
              <Form.Item name="moduleId" label="模块 ID" className="mb-0">
                <InputNumber className="w-full" min={0} precision={0} disabled={flow.busy} />
              </Form.Item>
            </div>
            <p className="mt-2 mb-0 text-xs text-[var(--srf-text-secondary)]">禅道产品或模块映射有特殊要求时可修改。</p>
          </div>
        </div>
      </Form>
    </div>
  </section>
}
