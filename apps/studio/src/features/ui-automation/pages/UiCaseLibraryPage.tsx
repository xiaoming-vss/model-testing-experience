import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Form, Modal, Popconfirm, Select, Table } from 'antd'
import { DeleteOutlined, EditOutlined, PlusOutlined, ReloadOutlined, SearchOutlined, UploadOutlined } from '@ant-design/icons'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { refreshCoverage } from '@/domain/cases/utils/refreshCoverage'
import { api, listItems } from '@/services/api'
import { listTotal } from '@/shared/api/request'
import { CaseInvalidationModal } from '@/shared/components/CaseInvalidationModal'
import { CaseInvalidatedTag } from '@/shared/components/CaseInvalidatedTag'
import { DebouncedSearchInput } from '@/shared/components/DebouncedSearchInput'
import { ListPagination } from '@/shared/components/ListPagination'
import { ListEmptyState } from '@/shared/components/ListEmptyState'
import { tableFooterClass } from '@/shared/utils/surfaceClasses'
import { libraryPageClass, libraryLayoutClass, libraryBoardClass, libraryCardShellClass, libraryToolbarGroupClass, libraryToolbarActionsClass,
  libraryQuickBarClass, libraryNameButtonClass, librarySearchClass } from '@/shared/utils/libraryClasses'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { message } from '@/shared/utils/feedback'
import { getErrorMessage } from '@/utils/format'
import { useUiCaseOptions } from '../hooks/useUiCaseOptions'
import { UiCaseDrawer } from '../components/UiCaseDrawer'
import { UiCaseMetadata } from '../components/UiCaseMetadata'
import { UiCaseGroups } from '../components/UiCaseGroups'
import { UiCaseImport } from '../components/UiCaseImport'
import type { UiCaseFilters, UiCaseLibraryItem, CreateUiTestCasePayload } from '../types'
import '@/shared/styles/surface-tokens.css'
import '@/shared/styles/list-table.css'

export function UiCaseLibraryPage() {
  const projectId = useWorkbenchStore(state => state.activeProjectId)
  return projectId ? <Library key={projectId} projectId={projectId} /> : <ListEmptyState description="请先选择项目" />
}

function Library({ projectId }: { projectId: string }) {
  const active = usePaneActive()
  const navigate = useNavigate()
  const client = useQueryClient()
  const canWrite = useProjectAccess(projectId).can('write')
  const options = useUiCaseOptions(projectId)
  const [filters, setFilters] = useState<UiCaseFilters>({ page: 1, pageSize: 20 })
  const [selected, select] = useState('')
  const [modal, setModal] = useState<'create' | 'import' | 'status'>()
  const close = () => setModal(undefined)
  const change = (next: UiCaseFilters) => setFilters(previous => ({ ...previous, page: 1, ...next }))
  const summary = useQuery({ queryKey: ['uiCaseSummary', projectId], queryFn: () => api.getProjectUiCaseSummary(projectId), enabled: active })
  const list = useQuery({ queryKey: ['uiCases', projectId, filters], queryFn: () => api.listProjectUiCases(projectId, filters), enabled: active })
  const rows = listItems(list.data)
  const total = listTotal(list.data)
  const mutation = useMutation({
    mutationFn: (action: () => Promise<unknown>) => action(),
    onError: error => message.error(getErrorMessage(error)),
    onSuccess: async () => {
      close()
      await refreshCoverage(client)
      void client.invalidateQueries({ queryKey: ['uiTestSuites'] })
    },
  })
  const error = summary.error ?? list.error ?? options.error
  const [form] = Form.useForm<CreateUiTestCasePayload>()
  return <div className={libraryPageClass}>
    <section className={libraryBoardClass}>
      <div className="tp-list-toolbar flex flex-wrap items-center gap-2">
        <div className={libraryToolbarGroupClass}>
          <h1 className="tp-list-title">UI 用例库</h1>
          <Select allowClear aria-label="前端应用" className="w-[180px]" placeholder="全部前端应用" options={options.repositories}
            value={filters.softwareRepositoryId} onChange={softwareRepositoryId => change({ softwareRepositoryId })} />
          <DebouncedSearchInput className={librarySearchClass} ariaLabel="搜索 UI 用例" placeholder="搜索 UI 用例名称" prefix={<SearchOutlined />} onCommit={keyword => change({ keyword })} />
        </div>
        <div className={libraryToolbarActionsClass}>
          <Button aria-label="刷新 UI 用例库" icon={<ReloadOutlined />} loading={list.isFetching} onClick={() => { void list.refetch(); void summary.refetch() }} />
          <Button disabled={!canWrite || !rows.length} onClick={() => setModal('status')}>管理用例状态</Button>
          <Button disabled={!canWrite} icon={<UploadOutlined />} onClick={() => setModal('import')}>导入</Button>
          <Button type="primary" disabled={!canWrite} icon={<PlusOutlined />} onClick={() => setModal('create')}>新建 UI 用例</Button>
        </div>
      </div>
      {error && <Alert type="error" title={getErrorMessage(error)} />}
      <div className={libraryLayoutClass}>
        <UiCaseGroups summary={summary.data} change={change} filters={filters} />
        <div className={libraryCardShellClass}>
          <div className={libraryQuickBarClass}>
            <div className={libraryToolbarGroupClass}>
              <strong>{filters.module || '用例状态'}</strong>
              {([[undefined, '全部'], [false, '有效'], [true, '已失效']] as const).map(([value, label]) =>
                <button key={label} className={`tp-chip${filters.invalidated === value ? ' active' : ''}`} aria-pressed={filters.invalidated === value}
                  onClick={() => change({ invalidated: value })}>{label}</button>)}
              <Select aria-label="功能用例绑定状态" className="w-[136px]" value={filters.bindingStatus ?? 'all'}
                options={[{ value: 'all', label: '全部绑定状态' }, { value: 'bound', label: '已绑定' }, { value: 'unbound', label: '未绑定' }, { value: 'needs_review', label: '待复核' }]}
                onChange={bindingStatus => change({ bindingStatus })} />
              <Select className="w-[180px]" allowClear showSearch={{ optionFilterProp: 'label' }} aria-label="来源需求" placeholder="全部来源需求"
                options={options.requirements} value={filters.requirementId} onChange={requirementId => change({ requirementId })} />
            </div>
            <span>共 {total} 条用例</span>
          </div>
          <div className="tp-list-body flex min-h-0 flex-1 flex-col"><div className="tp-list-scroll min-h-0 flex-1 overflow-auto p-4">
            <Table<UiCaseLibraryItem> className="tp-list-table" rowKey="caseId" rowClassName="cursor-pointer" pagination={false}
              scroll={{ x: 860 }} loading={list.isLoading} dataSource={rows} onRow={item => ({ onClick: () => select(item.caseId) })}
              columns={[
                { title: '用例名称', render: (_, item) => <><button className={libraryNameButtonClass} onClick={() => select(item.caseId)}>{item.name}</button>
                  <CaseInvalidatedTag invalidatedAt={item.invalidatedAt} /></> },
                { title: '前端应用', dataIndex: 'softwareRepositoryName' }, { title: '业务模块', dataIndex: 'module' },
                { title: '步骤', dataIndex: 'stepCount', width: 66 },
                { title: '功能用例', render: (_, item) => item.functionLinks.some(link => link.needsReview)
                  ? <span className="tp-tone-tag tone-amber">待复核</span> : item.functionLinks.length ? `已绑定 ${item.functionLinks.length}` : '未绑定' },
                { title: '测试集引用', dataIndex: 'suiteRefCount', width: 104 },
                { title: '操作', width: 100, onCell: () => ({ onClick: event => event.stopPropagation() }), render: (_, item) => <>
                  <Button type="text" disabled={!canWrite} aria-label={`编辑 ${item.name}`} icon={<EditOutlined />} onClick={() => navigate(`/ui-cases/${item.caseId}`)} />
                  <Popconfirm title="删除 UI 用例？" description="同时删除覆盖绑定、测试集引用和关联运行记录。" onConfirm={() => mutation.mutate(() => api.deleteUiCase(item.caseId))}>
                    <Button type="text" danger disabled={!canWrite} aria-label={`删除 ${item.name}`} icon={<DeleteOutlined />} />
                  </Popconfirm>
                </> },
              ]} />
          </div></div>
          <div className={`table-footer ${tableFooterClass}`}><ListPagination current={filters.page ?? 1} pageSize={filters.pageSize ?? 20}
            total={total} loading={list.isFetching} onChange={(page, pageSize) => change({ page, pageSize })} /></div>
        </div>
      </div>
    </section>
    {active && selected && <UiCaseDrawer key={selected} caseId={selected} close={() => select('')} />}
    {active && modal === 'import' && <UiCaseImport projectId={projectId} close={close} />}
    {active && modal === 'status' && <CaseInvalidationModal open scopeLabel={`UI 用例库 · 当前页 ${rows.length} 条`}
      cases={rows.map(item => ({ id: item.caseId, name: item.name, invalidatedAt: item.invalidatedAt }))} canWrite={canWrite} pending={mutation.isPending}
      onClose={close} onSubmit={(ids, invalidated) => mutation.mutate(() => api.batchInvalidateUiCases(projectId, ids, invalidated))} />}
    {active && modal === 'create' && <Modal open title="新建 UI 用例" onCancel={close} onOk={() => form.submit()} confirmLoading={mutation.isPending} okText="创建并编辑步骤">
      <Form form={form} layout="vertical" clearOnDestroy initialValues={{ softwareRepositoryId: filters.softwareRepositoryId, module: filters.module, requirementId: filters.requirementId }}
        onFinish={values => mutation.mutate(async () => {
          const item = await api.createProjectUiCase(projectId, { ...values, name: values.name.trim(), stepsJson: [] })
          navigate(`/ui-cases/${item.caseId}`)
        })}><UiCaseMetadata options={options} /></Form>
    </Modal>}
  </div>
}
