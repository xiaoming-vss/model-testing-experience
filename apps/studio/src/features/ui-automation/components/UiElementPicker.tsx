import { librarySearchClass } from '@/shared/utils/libraryClasses'
import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { Alert, Button, Modal, Table } from 'antd'
import { elementLibraryApi } from '@/features/element-library/api/elementLibrary.api'
import { DebouncedSearchInput } from '@/shared/components/DebouncedSearchInput'
import { ListPagination } from '@/shared/components/ListPagination'
import { listItems, listTotal } from '@/shared/api/request'
import { getErrorMessage } from '@/utils/format'
import '@/shared/styles/list-table.css'

export function UiElementPicker({ repositoryId, onSelect }: {
  repositoryId?: string | null
  onSelect: (type: string, value: string) => void
}) {
  const [open, setOpen] = useState(false)
  const [filters, setFilters] = useState({ keyword: '', page: 1, pageSize: 20 })
  const list = useQuery({
    queryKey: ['uiElements', repositoryId, filters],
    queryFn: () => elementLibraryApi.getElements(repositoryId!, filters),
    enabled: open && Boolean(repositoryId),
  })
  const detail = useMutation({
    mutationFn: elementLibraryApi.getElement,
    onSuccess: element => { onSelect(element.locatorType, element.locatorValue); setOpen(false) },
  })
  const error = list.error ?? detail.error
  return <>
    <Button type="link" size="small" disabled={!repositoryId} title={repositoryId ? '复制定位到当前步骤' : '请先选择前端应用'} onClick={() => setOpen(true)}>从元素库选择</Button>
    <Modal open={open} className="tp-surface" title="从元素库选择" footer={null} onCancel={() => setOpen(false)}>
      <DebouncedSearchInput ariaLabel="搜索元素" className={librarySearchClass} placeholder="搜索元素" onCommit={keyword => setFilters({ ...filters, keyword, page: 1 })} />
      {error && <Alert type="error" title={getErrorMessage(error)} />}
      <Table rowKey="elementId" className="tp-list-table" pagination={false} scroll={{ y: 320 }} loading={list.isFetching || detail.isPending}
        dataSource={listItems(list.data)} columns={[
          { title: '元素名称', render: (_, row) => <Button type="link" onClick={() => detail.mutate(row.elementId)}>{row.name}</Button> },
          { title: '范围', dataIndex: 'scope' }, { title: '定位', dataIndex: 'locatorType' },
        ]} />
      <ListPagination loading={list.isFetching} current={filters.page} total={listTotal(list.data)} pageSize={filters.pageSize}
        onChange={(page, pageSize) => setFilters({ ...filters, page, pageSize })} />
    </Modal>
  </>
}
