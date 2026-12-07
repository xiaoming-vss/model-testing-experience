import { useState } from 'react'
import { Alert, Button, Empty, Modal, Spin, Table, Tag, Upload } from 'antd'
import { DownloadOutlined, SearchOutlined, UploadOutlined } from '@ant-design/icons'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useWorkbenchStore } from '@/domain/projects/store/workbench.store'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { DebouncedSearchInput } from '@/shared/components/DebouncedSearchInput'
import { ListEmptyState } from '@/shared/components/ListEmptyState'
import { ListPagination } from '@/shared/components/ListPagination'
import { ListSurface } from '@/shared/components/ListSurface'
import { downloadStoredFile, uploadStoredFile } from '@/shared/api/files'
import { getTestData, listTestData, publishTestData, testDataKeys, type TestDataVersion } from '@/shared/api/testData'
import { usePaneActive } from '@/shared/ui/paneActivity'
import { formatBytes } from '@/shared/utils/value'
import { DEFAULT_PAGE_SIZE } from '@/shared/utils/pagination'
import { saveBlob } from '@/shared/utils/download'
import { message } from '@/shared/utils/feedback'
import { formatTime, getErrorMessage } from '@/utils/format'
import '@/shared/styles/surface-tokens.css'

const domainLabels = { api: 'API 测试', ui: 'UI 测试', perf: '性能测试' }

function TestDataUpload({ projectId, assetId, onCancel, onSaved }: {
  projectId: string
  assetId?: string
  onCancel: () => void
  onSaved: (assetId: string) => void
}) {
  const [file, setFile] = useState<File>()
  const [uploaded, setUploaded] = useState('')
  const mutation = useMutation({
    mutationFn: async (selected: File) => {
      const fileId = uploaded || await uploadStoredFile(projectId, selected, 'test_data')
      setUploaded(fileId)
      return publishTestData(projectId, fileId, assetId)
    },
    onSuccess: (result) => onSaved(result.assetId),
  })
  return <Modal
    open title={assetId ? '上传新版' : '上传测试文件'}
    okText={assetId ? '确认上传新版' : '确认上传'} cancelText="取消"
    confirmLoading={mutation.isPending} closable={!mutation.isPending}
    keyboard={!mutation.isPending} mask={{ closable: !mutation.isPending }}
    cancelButtonProps={{ disabled: mutation.isPending }}
    okButtonProps={{ disabled: !file }}
    onOk={() => { if (file) mutation.mutate(file) }} onCancel={onCancel}
  >
    <div className="grid gap-3">
      {assetId ? <p className="m-0 text-xs text-[var(--srf-text-secondary)]">已有引用和执行记录会保留原版本。</p> : null}
      <Upload showUploadList={false} disabled={mutation.isPending}
        beforeUpload={selected => { setFile(selected); setUploaded(''); mutation.reset(); return false }}>
        <Button icon={<UploadOutlined />} disabled={mutation.isPending}>选择本地文件</Button>
      </Upload>
      {file ? <div className="[overflow-wrap:anywhere]">{file.name} · {formatBytes(file.size)}</div> : null}
      {mutation.error ? <Alert showIcon type="error" title={getErrorMessage(mutation.error)} /> : null}
    </div>
  </Modal>
}

function TestDataLibrary({ projectId }: { projectId: string }) {
  const active = usePaneActive()
  const client = useQueryClient()
  const { can } = useProjectAccess(projectId)
  const [assetId, setAssetId] = useState('')
  const [search, setSearch] = useState('')
  const [page, setPage] = useState(1)
  const [pageSize, setPageSize] = useState(DEFAULT_PAGE_SIZE)
  const [uploading, setUploading] = useState(false)
  const files = useQuery({
    queryKey: testDataKeys.list(projectId, search, page, pageSize),
    queryFn: () => listTestData(projectId, search, page, pageSize),
    enabled: active && !!projectId && !assetId && can('read'),
  })
  const detail = useQuery({
    queryKey: testDataKeys.asset(projectId, assetId),
    queryFn: () => getTestData(projectId, assetId),
    enabled: active && !!projectId && !!assetId && can('read'),
  })
  const download = useMutation({
    mutationFn: async (file: TestDataVersion) => {
      const result = await downloadStoredFile(file.fileId)
      saveBlob(result.blob, result.filename || file.filename)
    },
    onError: error => message.error(getErrorMessage(error)),
  })
  const selected = assetId ? detail : files

  return <div className="workbench-page tp-surface tp-list-surface flex min-h-0 min-w-0 flex-col p-[var(--app-page-gutter)]">
    <ListSurface
      ariaLabelledBy="test-data-title"
      toolbar={<div className="tp-list-toolbar flex flex-wrap gap-2">
        {assetId ? <Button type="link" className="px-0"
          onClick={() => { setAssetId(''); setSearch(''); setPage(1) }}>测试数据</Button> : null}
        <h1 id="test-data-title" className="tp-list-title">{assetId ? '文件详情' : '测试数据'}</h1>
        {!assetId && can('read') ? <DebouncedSearchInput ariaLabel="搜索测试数据" placeholder="搜索文件名称"
          className="w-[230px] max-[540px]:order-last max-[540px]:w-full" prefix={<SearchOutlined />}
          onCommit={value => { setSearch(value); setPage(1) }} /> : null}
        {can('write') && (!assetId || detail.data) ? <Button type="primary" className="ml-auto"
          icon={<UploadOutlined />} onClick={() => setUploading(true)}>{assetId ? '上传新版' : '上传文件'}</Button> : null}
      </div>}
      footer={!assetId && files.data ? <ListPagination
        current={page} pageSize={pageSize} total={files.data.total} loading={files.isFetching}
        onChange={(next, size) => { setPage(next); setPageSize(size) }}
      /> : undefined}
    >
      {!projectId || !can('read') ? <ListEmptyState description={projectId ? '当前角色无权查看测试数据' : '请先选择项目'} />
        : selected.error ? <Alert type="error" showIcon title={getErrorMessage(selected.error)}
          action={<Button size="small" onClick={() => void selected.refetch()}>重试</Button>} />
          : selected.isPending ? <div className="grid min-h-32 place-items-center"><Spin /></div>
            : assetId && detail.data ? <div className="grid gap-5">
              <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                <strong className="text-base [overflow-wrap:anywhere]">{detail.data.name}</strong>
                <Tag color="blue">v{detail.data.latest.number} · 最新</Tag>
              </div>
              <section aria-labelledby="test-data-versions">
                <h2 id="test-data-versions" className="mb-2 text-sm font-semibold">版本记录</h2>
                <Table className="tp-list-table" size="small" pagination={false}
                  rowKey="fileId" dataSource={detail.data.versions}
                  columns={[
                    { title: '版本', dataIndex: 'number', render: (number: number) => <Tag>v{number}</Tag> },
                    { title: '文件名称', dataIndex: 'filename', className: '[overflow-wrap:anywhere]' },
                    { title: '大小', dataIndex: 'size', responsive: ['sm'], render: (size: number) => formatBytes(size) },
                    { title: '上传时间', dataIndex: 'uploadedAt', responsive: ['md'], render: formatTime },
                    { title: '操作', align: 'right', render: (_, file) => <Button type="text" size="small"
                      icon={<DownloadOutlined />} aria-label={`下载 v${file.number} ${file.filename}`}
                      title={`下载 v${file.number} ${file.filename}`}
                      loading={download.isPending && download.variables?.fileId === file.fileId}
                      onClick={() => download.mutate(file)} /> },
                  ]} />
              </section>
              <section aria-labelledby="test-data-references">
                <h2 id="test-data-references" className="mb-2 text-sm font-semibold">引用来源 <Tag>{detail.data.references.length} 处</Tag></h2>
                <Table className="tp-list-table" size="small" pagination={false} dataSource={detail.data.references}
                  rowKey={ref => `${ref.domain}:${ref.caseId}:${ref.location}:${ref.version}`}
                  locale={{ emptyText: <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无引用" /> }}
                  columns={[
                    { title: '测试用例', render: (_, ref) => <div className="[overflow-wrap:anywhere]"><strong>{ref.caseName}</strong>
                      <div className="text-xs text-[var(--srf-text-secondary)]">{domainLabels[ref.domain]} · {ref.location}</div>
                    </div> },
                    { title: '版本', dataIndex: 'version', render: (number: number) => <Tag>v{number}</Tag> },
                  ]} />
              </section>
            </div> : files.data?.items.length ? <Table className="tp-list-table" size="middle" rowKey="assetId"
              pagination={false} dataSource={files.data.items} columns={[
                { title: '文件名称', render: (_, file) => <Button type="link" className="h-auto max-w-full whitespace-normal px-0 text-left [overflow-wrap:anywhere]"
                  onClick={() => setAssetId(file.assetId)}>{file.name}</Button> },
                { title: '最新版本', render: (_, file) => <Tag color="blue">v{file.latest.number}</Tag> },
                { title: '大小', responsive: ['sm'], render: (_, file) => formatBytes(file.latest.size) },
                { title: '更新时间', responsive: ['md'], render: (_, file) => formatTime(file.latest.uploadedAt) },
              ]} /> : <ListEmptyState description={search ? '没有匹配的测试数据' : '当前项目还没有测试数据'} />}
    </ListSurface>
    {active && uploading ? <TestDataUpload projectId={projectId} assetId={assetId || undefined}
      onCancel={() => setUploading(false)} onSaved={id => {
        setUploading(false)
        setAssetId(id)
        void client.invalidateQueries({ queryKey: testDataKeys.project(projectId) })
        message.success('测试文件已上传')
      }} /> : null}
  </div>
}

export function TestDataLibraryPage() {
  const projectId = useWorkbenchStore(state => state.activeProjectId) ?? ''
  return <TestDataLibrary key={projectId} projectId={projectId} />
}
