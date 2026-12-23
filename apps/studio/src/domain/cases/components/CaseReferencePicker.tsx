import { librarySearchClass } from '@/shared/utils/libraryClasses'
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { Alert, Input, Modal, Radio, Table } from 'antd'
import { api, listItems } from '@/services/api'
import { listTotal } from '@/shared/api/request'
import { DebouncedSearchInput } from '@/shared/components/DebouncedSearchInput'
import { ListPagination } from '@/shared/components/ListPagination'
import { getErrorMessage } from '@/utils/format'
import '@/shared/styles/list-table.css'

type Props = {
  projectId: string
  excluded: string[]
  target: 'suite' | 'function' | 'ui'
  pending: boolean
  onClose: () => void
  onConfirm: (ids: string[], coverage: 'full' | 'partial', limitations: string) => void
}

export function CaseReferencePicker({ projectId, excluded, target, pending, onClose, onConfirm }: Props) {
  const [ids, setIds] = useState<string[]>([])
  const [coverage, setCoverage] = useState<'full' | 'partial'>('full')
  const [limitations, setLimitations] = useState('')
  const [keyword, setKeyword] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(20)
  const filters = { keyword, page, pageSize, invalidated: false }
  const query = useQuery({
    queryKey: [target === 'function' ? 'caseLibraryCases' : 'uiCases', projectId, 'picker', filters],
    queryFn: async () => {
      if (target === 'function') {
        const data = await api.getProjectFunctionTestCases(projectId, filters)
        return { total: listTotal(data), items: listItems(data).map(item => ({ id: item.caseId ?? '', name: item.title, module: item.module })) }
      }
      const data = await api.listProjectUiCases(projectId, filters)
      return { total: listTotal(data), items: listItems(data).map(item => ({ id: item.caseId, name: item.name, module: item.module })) }
    },
  })
  const multiple = target === 'suite'
  return <Modal open width={720} className="tp-surface" onCancel={onClose}
    title={multiple ? '从 UI 用例库勾选引用' : target === 'function' ? '绑定功能用例' : '绑定已有 UI 用例'}
    confirmLoading={pending} okButtonProps={{ disabled: !ids.length }} okText={multiple ? `添加引用（${ids.length}）` : '确认绑定'}
    onOk={() => onConfirm(ids, coverage, limitations)}>
    <DebouncedSearchInput ariaLabel="搜索用例" className={librarySearchClass} placeholder="搜索用例名称"
      onCommit={value => { setKeyword(value); setPage(1) }} />
    {query.error && <Alert type="error" title={getErrorMessage(query.error)} />}
    <Table rowKey="id" className="tp-list-table my-3" pagination={false} loading={query.isFetching} scroll={{ y: 310 }}
      columns={[{ title: '用例名称', dataIndex: 'name' }, { title: '业务模块', dataIndex: 'module' }]}
      dataSource={query.data?.items} rowSelection={{
        type: multiple ? 'checkbox' : 'radio', preserveSelectedRowKeys: true, selectedRowKeys: ids,
        getCheckboxProps: item => ({ disabled: !item.id || excluded.includes(item.id), 'aria-label': item.name }),
        onChange: keys => setIds(keys.map(String)),
      }} />
    <ListPagination current={page} pageSize={pageSize} total={query.data?.total ?? 0} loading={query.isFetching}
      onChange={(next, size) => { setPage(next); setPageSize(size) }} />
    {!multiple && <div className="mt-4 grid gap-2">
      <Radio.Group value={coverage} onChange={event => setCoverage(event.target.value)}
        options={[{ label: '完全覆盖', value: 'full' }, { label: '部分覆盖', value: 'partial' }]} />
      <Input.TextArea maxLength={1000} placeholder="覆盖限制（可选）" value={limitations} onChange={event => setLimitations(event.target.value)} />
    </div>}
  </Modal>
}
