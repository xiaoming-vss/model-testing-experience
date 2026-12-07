import { useState } from 'react'
import { Alert, Button, Empty, Modal, Radio, Select, Spin } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { DebouncedSearchInput } from '@/shared/components/DebouncedSearchInput'
import { ListPagination } from '@/shared/components/ListPagination'
import { getTestData, listTestData, testDataKeys, type TestDataVersion } from '@/shared/api/testData'
import { DEFAULT_PAGE_SIZE } from '@/shared/utils/pagination'
import { getErrorMessage } from '@/utils/format'

type PickerProps = {
  projectId: string
  currentFileId?: string
  accepts?: (file: TestDataVersion) => boolean
  onSelect: (file: TestDataVersion) => void
}

function TestDataPicker({ projectId, currentFileId, accepts, onSelect, onCancel }: PickerProps & { onCancel: () => void }) {
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE)
  const [assetId, setAssetId] = useState('')
  const [fileId, setFileId] = useState('')
  const files = useQuery({
    queryKey: testDataKeys.list(projectId, search, page, pageSize),
    queryFn: () => listTestData(projectId, search, page, pageSize),
  })
  const detail = useQuery({
    queryKey: testDataKeys.asset(projectId, assetId),
    queryFn: () => getTestData(projectId, assetId),
    enabled: !!assetId,
  })
  const versions = (detail.data?.versions ?? []).filter(file => !accepts || accepts(file))
  const selected = fileId
    ? versions.find(file => file.fileId === fileId)
    : versions.find(file => file.fileId === currentFileId)
  const error = files.error || detail.error
  const latest = detail.data?.latest.number

  return <Modal
    open
    title="从测试数据选择"
    width={560}
    okText="确认引用"
    cancelText="取消"
    okButtonProps={{ disabled: !selected || !!error }}
    onOk={() => { if (selected) onSelect(selected) }}
    onCancel={onCancel}
  >
    <div className="grid min-w-0 gap-3">
      <DebouncedSearchInput
        ariaLabel="搜索可引用文件"
        placeholder="搜索文件名称"
        className="w-full"
        onCommit={value => {
          if (value === search) return
          setSearch(value); setPage(1); setAssetId(''); setFileId('')
        }}
      />
      {error ? <Alert type="error" showIcon title={getErrorMessage(error)}
        action={<Button size="small" onClick={() => void (files.error ? files : detail).refetch()}>重试</Button>} /> : null}
      {files.isPending ? <Spin /> : null}
      {files.data && files.data.items.length === 0 ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
        description={search ? '没有匹配的测试数据' : '当前项目还没有测试数据'} /> : null}
      {files.data?.items.length ? <Radio.Group
        className="grid max-h-72 w-full overflow-y-auto"
        aria-label="测试文件"
        value={assetId}
        onChange={event => { setAssetId(event.target.value); setFileId('') }}
      >
        {files.data.items.map(asset => <Radio
          className="mr-0 border-b border-[var(--app-surface-divider)] py-2 [overflow-wrap:anywhere]"
          key={asset.assetId}
          value={asset.assetId}
        >{asset.name}</Radio>)}
      </Radio.Group> : null}
      {files.data && (files.data.total > pageSize || pageSize !== DEFAULT_PAGE_SIZE) ? <div className="table-footer">
        <ListPagination compact current={page} pageSize={pageSize} total={files.data.total} loading={files.isFetching}
          onChange={(next, size) => { setPage(next); setPageSize(size); setAssetId(''); setFileId('') }} />
      </div> : null}
      {assetId && detail.isPending ? <Spin /> : null}
      {detail.data ? <div className="grid gap-y-1">
        <label htmlFor="test-data-version">文件版本</label>
        <Select
          id="test-data-version"
          aria-label="文件版本"
          placeholder={versions.length ? '选择具体版本' : '没有符合当前测试要求的版本'}
          value={selected?.fileId}
          disabled={!versions.length}
          options={versions.map(file => ({
            value: file.fileId,
            label: `v${file.number}${file.number === latest ? ' · 最新' : ''} · ${file.filename}`,
          }))}
          onChange={setFileId}
        />
      </div> : null}
    </div>
  </Modal>
}

export function TestDataPickerButton({ disabled, label = '从测试数据选择', ...props }: PickerProps & { disabled?: boolean; label?: string }) {
  const [open, setOpen] = useState(false)
  return <>
    <Button size="small" disabled={disabled || !props.projectId} onClick={() => setOpen(true)}>{label}</Button>
    {open ? <TestDataPicker key={props.projectId} {...props} onCancel={() => setOpen(false)}
      onSelect={file => { setOpen(false); props.onSelect(file) }} /> : null}
  </>
}
