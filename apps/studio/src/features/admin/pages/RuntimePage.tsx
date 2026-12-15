import { DatabasePanel } from './DatabasePanel'
import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Alert, Button, Form, Input, InputNumber, Modal, Segmented, Select, Switch, Table, Tag, Typography } from 'antd'
import { ActionButton } from '@/shared/components/ActionButton'
import { ListSurface } from '@/shared/components/ListSurface'
import { message } from '@/shared/utils/feedback'
import { formatTime, getErrorMessage } from '@/utils/format'
import { domains, runtimeApi, type Domain, type NodeRule, type Policy, type Runtime, type WorkerNode } from '../api/runtime.api'
import '@/shared/styles/surface-tokens.css'
import '@/shared/styles/list-table.css'

const label = /^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$/
const domainColumn = { title: '任务域', dataIndex: 'domain', render: (domain: Domain) => domains[domain] }
const domainOptions = Object.entries(domains).map(([value, name]) => ({ value, label: name }))
const statusNames: Record<string, string> = {
  pending: '待领取', queued: '排队中', claimed: '已领取', running: '运行中', stopping: '停止中', stopped: '已停止',
  success: '成功', completed: '已完成', succeeded: '成功', failed: '失败', error: '异常', canceled: '已取消',
  partial: '部分成功', unknown: '结果未知', skipped: '已跳过', quarantined: '已隔离',
}
type Edit = { node: WorkerNode } | { policy?: Policy }

function DispatchEditor({ edit, data, close, saved }: { edit: Edit; data: Runtime; close: () => void; saved: () => void }) {
  const [form] = Form.useForm()
  const node = 'node' in edit ? edit.node : undefined
  const policy = 'policy' in edit ? edit.policy : undefined
  const mutation = useMutation({
    mutationFn: (values: NodeRule & Policy) => node
      ? runtimeApi.node({ domain: node.domain, workerId: node.workerId, labels: values.labels, draining: values.draining })
      : runtimeApi.policy({ ...values, requiredLabel: values.requiredLabel ?? '' }),
    onSuccess: () => { message.success('调度设置已保存'); saved() },
  })
  const projects = Object.entries(data.projects).map(([value, name]) => ({ value, label: name }))
  return <Modal title={node ? '节点调度' : '项目调度策略'} open onCancel={close} onOk={() => form.submit()}
    okText="保存" cancelText="取消" confirmLoading={mutation.isPending}>
    <Form form={form} layout="vertical" initialValues={node ?? policy ?? { domain: 'ai', maxActive: 0 }} onFinish={mutation.mutate}>
      {node ? <>
        <p className="mb-4 break-all">{domains[node.domain]} · {node.workerId}</p>
        <Form.Item name="labels" label="节点标签" extra="输入后按回车确认，最多 16 个。"
          rules={[{ type: 'array', max: 16, defaultField: { pattern: label, message: '标签需以英文字母或数字开头，仅含字母、数字、点、横线和下划线，最长 64 位' } }]}>
          <Select mode="tags" tokenSeparators={[',']} />
        </Form.Item>
        <Form.Item name="draining" valuePropName="checked" label="暂停领取" extra="已有任务继续执行，关闭后可重新领取。"><Switch /></Form.Item>
      </> : <>
        <Form.Item name="projectId" label="项目" rules={[{ required: true }]}>
          <Select showSearch optionFilterProp="label" options={projects} disabled={Boolean(policy)} />
        </Form.Item>
        <Form.Item name="domain" label="任务域" rules={[{ required: true }]}><Select options={domainOptions} disabled={Boolean(policy)} /></Form.Item>
        <Form.Item name="requiredLabel" label="所需节点标签" extra="留空不限节点。没有匹配节点时任务将等待。"
          rules={[{ pattern: label, message: '请输入有效的节点标签' }]}><Input maxLength={64} /></Form.Item>
        <Form.Item name="maxActive" label="并发上限" rules={[{ required: true }]} extra="0 表示不限。清空标签并设为 0 可移除策略。">
          <InputNumber min={0} max={10000} precision={0} />
        </Form.Item>
      </>}
      {mutation.error && <Alert type="error" title={getErrorMessage(mutation.error)} />}
    </Form>
  </Modal>
}

function RuntimeTables({ data, tab, edit }: { data: Runtime; tab: string; edit: (value: Edit) => void }) {
  const project = { title: '项目', dataIndex: 'projectId', render: (id: string) => data.projects[id] ?? id ?? '—' }
  const common = { className: 'tp-list-table', pagination: false as const, scroll: { x: 850 } }
  if (tab === '执行节点') return <Table<WorkerNode> {...common} dataSource={data.nodes} rowKey={r => r.domain + '/' + r.workerId} columns={[
    domainColumn, { title: '节点', dataIndex: 'workerId', ellipsis: true },
    { title: '状态', render: (_, r) => <Tag color={r.draining ? 'orange' : r.online ? 'green' : undefined}>{r.draining ? '排空中' : r.online ? '在线' : '离线'}</Tag> },
    { title: '执行中', dataIndex: 'active' },
    { title: '标签', render: (_, r) => r.labels.join('、') || '—' },
    { title: '能力', ellipsis: true, render: (_, r) => r.capabilities.join('、') || '—' },
    { title: '最后联系', render: (_, r) => formatTime(r.lastSeenAt) },
    { title: '操作', render: (_, node) => <Button type="link" onClick={() => edit({ node })}>设置</Button> },
  ]} />
  if (tab === '项目策略') return <Table<Policy> {...common} dataSource={data.policies} rowKey={r => r.domain + '/' + r.projectId} columns={[
    project, domainColumn, { title: '所需标签', render: (_, r) => r.requiredLabel || '不限' },
    { title: '并发上限', render: (_, r) => r.maxActive || '不限' },
    { title: '操作', render: (_, policy) => <Button type="link" onClick={() => edit({ policy })}>编辑</Button> },
  ]} />
  if (tab === '近期任务') return <Table<Runtime['tasks'][number]> {...common} dataSource={data.tasks} rowKey={r => r.domain + '/' + r.taskId} columns={[
    project, domainColumn, { title: '任务编号', dataIndex: 'taskId', ellipsis: true },
    { title: '状态', render: (_, r) => statusNames[r.status] ?? r.status },
    { title: '节点', render: (_, r) => r.workerId || '—', ellipsis: true },
    { title: '入队时间', render: (_, r) => formatTime(r.createdAt) },
    { title: '追踪编号', render: (_, r) => r.traceId ? <Typography.Text ellipsis copyable>{r.traceId}</Typography.Text> : '—' },
  ]} />
  return <Table {...common} dataSource={data.queues} rowKey="domain" columns={[
    domainColumn, { title: '排队中', dataIndex: 'pending' }, { title: '执行中', dataIndex: 'active' },
    { title: '最长等待', render: (_, r) => r.pending ? r.oldestSeconds + ' 秒' : '—' },
    { title: '结果未知', dataIndex: 'unknown' },
  ]} />
}

export default function RuntimePage({ adminId }: { adminId?: string }) {
  const admin = Boolean(adminId)
  const [tab, setTab] = useState('任务队列')
  const [edit, setEdit] = useState<Edit>()
  const query = useQuery({ queryKey: ['runtime', adminId], queryFn: runtimeApi.overview,
    enabled: admin && tab !== '数据库', refetchInterval: edit ? false : 15000 })
  const database = useQuery({ queryKey: ['runtime', adminId, 'database'], queryFn: runtimeApi.database,
    enabled: admin && tab === '数据库', refetchInterval: 15000 })
  const current = tab === '数据库' ? database : query
  if (!admin) return <Alert type="error" title="仅系统管理员可以访问运行中心" />
  return <div className="workbench-page tp-list-surface tp-surface">
    <div className="flex min-h-0 flex-1 flex-col gap-3 px-[var(--app-page-gutter)] pt-3 pb-4">
      <Segmented className="self-start" options={['任务队列', '执行节点', '近期任务', '项目策略', '数据库']} value={tab} onChange={setTab} />
      <ListSurface ariaLabelledBy="runtime-title" scrollAriaBusy={current.isFetching} toolbar={<div className="tp-list-toolbar flex-wrap">
        <h1 id="runtime-title" className="tp-list-title">运行中心</h1>
        <Typography.Text type="secondary">{tab === '近期任务' ? '最近 100 条' : tab === '执行节点' ? '最近 500 个节点 · 90 秒内联系视为在线' : '每 15 秒刷新'}</Typography.Text>
        <div className="ml-auto flex gap-2">
          {tab === '项目策略' && <Button type="primary" disabled={!query.data} onClick={() => setEdit({})}>设置策略</Button>}
          <ActionButton operation="refresh" loading={current.isFetching} onClick={() => void current.refetch()} />
        </div>
      </div>}>
        {current.error && <Alert type="error" title={getErrorMessage(current.error)} />}
        {tab === '数据库' && database.data && <DatabasePanel data={database.data} />}
        {tab !== '数据库' && query.data && <RuntimeTables data={query.data} tab={tab} edit={setEdit} />}
      </ListSurface>
      {edit && query.data && <DispatchEditor edit={edit} data={query.data} close={() => setEdit(undefined)}
        saved={() => { setEdit(undefined); void query.refetch() }} />}
    </div>
  </div>
}
