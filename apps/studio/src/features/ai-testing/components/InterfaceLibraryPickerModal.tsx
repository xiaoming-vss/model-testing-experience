import { PlusOutlined, SearchOutlined } from '@ant-design/icons'
import { Alert, Button, Checkbox, Input, Modal, Select, Spin, Tag } from 'antd'
import { useQueries, useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { interfaceLibraryApi } from '@/features/interface-library/api/interfaceLibrary.api'
import type { ApiInterfaceListItem, RequirementSoftwareRepository } from '@/features/interface-library/types'
import type { ListResponse } from '@/shared/api/request'
import { listItems, listTotal } from '@/services/api'
import { MethodBadge } from '@/shared/components/MethodBadge'
import { getErrorMessage } from '@/utils/format'
import styles from '../styles/interface-config-workspace.module.css'

const PAGE_SIZE = 100

async function fetchAllInterfaces(
  fetchPage: (page: number) => Promise<ListResponse<ApiInterfaceListItem>>,
): Promise<ApiInterfaceListItem[]> {
  const first = await fetchPage(1)
  const remaining = Math.ceil(listTotal(first) / PAGE_SIZE) - 1
  const rest = await Promise.all(Array.from({ length: Math.max(0, remaining) }, (_, index) => fetchPage(index + 2)))
  return [first, ...rest].flatMap(page => listItems(page))
}

function useLibraryCatalog(open: boolean, projectId: string, requirementId: string, scope: 'requirement' | 'project') {
  const bindingsQuery = useQuery({
    queryKey: ['requirementSoftwareRepositories', requirementId],
    queryFn: () => interfaceLibraryApi.getRequirementSoftwareRepositories(requirementId),
    enabled: open && Boolean(requirementId),
  })
  const bindings = useMemo(() => listItems(bindingsQuery.data) as RequirementSoftwareRepository[], [bindingsQuery.data])
  const boundRepositoryIds = useMemo(() => bindings.map(item => item.softwareRepositoryId), [bindings])
  const bindingsReady = bindingsQuery.isSuccess || bindingsQuery.isError
  const useAllRepositories = scope === 'project' || (bindingsReady && boundRepositoryIds.length === 0)

  const repositoryQueries = useQueries({
    queries: !open || useAllRepositories ? [] : boundRepositoryIds.map(repoId => ({
      queryKey: ['apiInterfaces', 'capturePicker', repoId],
      queryFn: () => fetchAllInterfaces(page => interfaceLibraryApi.getSoftwareRepositoryApiInterfaces(repoId, { page, pageSize: PAGE_SIZE })),
      enabled: open,
    })),
  })
  const projectQuery = useQuery({
    queryKey: ['apiInterfaces', 'capturePicker', 'project', projectId],
    queryFn: () => fetchAllInterfaces(page => interfaceLibraryApi.getProjectApiInterfaces(projectId, { page, pageSize: PAGE_SIZE })),
    enabled: open && useAllRepositories && Boolean(projectId),
  })

  const allItems = useMemo(() => {
    const raw = useAllRepositories ? (projectQuery.data ?? []) : repositoryQueries.flatMap(query => query.data ?? [])
    const dedup = new Map<string, ApiInterfaceListItem>()
    for (const item of raw) {
      if (!dedup.has(item.interfaceId)) dedup.set(item.interfaceId, item)
    }
    return [...dedup.values()]
  }, [projectQuery.data, repositoryQueries, useAllRepositories])

  return {
    allItems,
    boundRepositoryIds,
    useAllRepositories,
    bindingsError: bindingsQuery.isError ? bindingsQuery.error : undefined,
    loading: bindingsQuery.isLoading || (useAllRepositories ? projectQuery.isLoading : repositoryQueries.some(q => q.isLoading)),
    error: projectQuery.error ?? repositoryQueries.find(q => q.error)?.error,
    retry: () => {
      if (useAllRepositories) void projectQuery.refetch()
      else repositoryQueries.forEach(query => { void query.refetch() })
    },
  }
}

type Props = {
  open: boolean
  projectId: string
  requirementId: string
  existingInterfaceIds: readonly string[]
  saving: boolean
  versionChanged?: boolean
  uncertainAdd?: boolean
  errorMessage?: string
  onReplayAdd?: () => Promise<void>
  onCancel: () => void
  onConfirm: (interfaceIds: string[]) => Promise<boolean>
}

export function InterfaceLibraryPickerModal({
  open, projectId, requirementId, existingInterfaceIds, saving, versionChanged = false,
  uncertainAdd = false, errorMessage, onReplayAdd, onCancel, onConfirm,
}: Props) {
  const [scope, setScope] = useState<'requirement' | 'project'>('requirement')
  const [keyword, setKeyword] = useState('')
  const [repositoryFilter, setRepositoryFilter] = useState<string>('all')
  const [checkedIds, setCheckedIds] = useState<string[]>([])
  const catalog = useLibraryCatalog(open, projectId, requirementId, scope)

  const existingSet = useMemo(() => new Set(existingInterfaceIds), [existingInterfaceIds])
  const effectiveChecked = useMemo(() => checkedIds.filter(id => !existingSet.has(id)), [checkedIds, existingSet])
  const checkedSet = useMemo(() => new Set(effectiveChecked), [effectiveChecked])
  const repositoryOptions = useMemo(() => {
    const map = new Map<string, string>()
    for (const item of catalog.allItems) map.set(item.softwareRepositoryId, item.softwareRepositoryName)
    return [{ value: 'all', label: '全部仓库' }, ...[...map].map(([value, label]) => ({ value, label }))]
  }, [catalog.allItems])
  const visibleItems = useMemo(() => {
    const needle = keyword.trim().toLocaleLowerCase()
    return catalog.allItems.filter(item => {
      if (repositoryFilter !== 'all' && item.softwareRepositoryId !== repositoryFilter) return false
      if (!needle) return true
      return [item.name, item.path, item.method, item.softwareRepositoryName, ...(item.tags ?? [])]
        .some(field => field?.toLocaleLowerCase().includes(needle))
    })
  }, [catalog.allItems, repositoryFilter, keyword])

  function resetAndClose() {
    setCheckedIds([]); setKeyword(''); setRepositoryFilter('all'); onCancel()
  }

  async function handleConfirm() {
    if (!effectiveChecked.length || saving || versionChanged || uncertainAdd) return
    const ok = await onConfirm(effectiveChecked)
    if (ok) { setCheckedIds([]); setKeyword(''); setRepositoryFilter('all') }
  }

  return (
    <Modal open={open} width={660} title="从项目接口库手动添加" destroyOnHidden
      className={`tp-surface ${styles.surface}`} onCancel={resetAndClose}
      footer={
        <div className="flex w-full flex-wrap items-center justify-between gap-2">
          <span className="text-xs text-(--srf-text-secondary)">
            已勾选 <b className="text-(--srf-text)">{effectiveChecked.length}</b> 个新接口（自动防止重复添加）
          </span>
          <div className="flex items-center gap-2">
            <Button onClick={resetAndClose} disabled={saving && !uncertainAdd}>取消</Button>
            <Button type="primary" icon={<PlusOutlined aria-hidden />} loading={saving && !uncertainAdd}
              disabled={!effectiveChecked.length || versionChanged || uncertainAdd} onClick={() => void handleConfirm()}>
              加入接口清单（{effectiveChecked.length}）
            </Button>
          </div>
        </div>
      }>
      <div className="flex flex-col gap-3">
        <div className="flex min-w-0 flex-wrap items-center justify-between gap-2">
          <div className="inline-flex flex-wrap items-center gap-1.5">
            <Tag className="m-0" color={catalog.useAllRepositories ? 'default' : 'processing'}>
              {catalog.useAllRepositories ? '项目全部接口' : `需求关联仓库（${catalog.boundRepositoryIds.length}）`}
            </Tag>
            {catalog.boundRepositoryIds.length > 0 && catalog.useAllRepositories ? (
              <Button type="link" size="small" onClick={() => { setScope('requirement'); setRepositoryFilter('all') }}>
                仅看需求关联仓库
              </Button>
            ) : null}
            {!catalog.useAllRepositories ? (
              <Button type="link" size="small" onClick={() => { setScope('project'); setRepositoryFilter('all') }}>
                切换到项目全部接口
              </Button>
            ) : null}
          </div>
          <span className="text-[11px] text-(--srf-text-secondary)">添加后将即时写入当前配置</span>
        </div>

        <div className="flex w-full min-w-0 flex-wrap items-center gap-2">
          <Input type="search" allowClear autoFocus prefix={<SearchOutlined aria-hidden />} aria-label="搜索接口库接口"
            placeholder="搜索接口名称、路径、标签或仓库" value={keyword} onChange={event => setKeyword(event.target.value)}
            className="min-w-[200px] flex-1" />
          {repositoryOptions.length > 2 ? (
            <Select aria-label="按仓库筛选接口库" value={repositoryFilter} onChange={setRepositoryFilter}
              options={repositoryOptions} className="w-[180px]" />
          ) : null}
        </div>

        {versionChanged ? (
          <Alert showIcon type="warning" title="当前候选或配置版本已变化"
            description="为避免把已选接口误写到其他候选版本，已锁定本次提交；请关闭弹窗并核对最新版本后再手动添加。" />
        ) : null}
        {uncertainAdd ? (
          <Alert showIcon type="warning" title="上次添加请求的结果尚未确认"
            description="请求可能已送达，请先重试上次请求，避免重复写入或重复派生候选。"
            action={onReplayAdd ? <Button size="small" onClick={() => void onReplayAdd()}>重试上次请求</Button> : undefined} />
        ) : null}
        {!uncertainAdd && errorMessage ? <Alert showIcon type="error" title={errorMessage} /> : null}
        {catalog.bindingsError ? <Alert showIcon type="warning" title={`读取需求关联仓库失败：${getErrorMessage(catalog.bindingsError)}`} /> : null}
        {catalog.error ? (
          <Alert showIcon type="error" title={`读取接口库失败：${getErrorMessage(catalog.error)}`}
            action={<Button size="small" onClick={catalog.retry}>重试</Button>} />
        ) : null}

        <div className="flex max-h-[52vh] min-h-[220px] flex-col gap-2 overflow-y-auto pr-0.5">
          {catalog.loading ? (
            <div className="flex flex-1 items-center justify-center py-10"><Spin /></div>
          ) : visibleItems.length ? visibleItems.map(item => {
            const added = existingSet.has(item.interfaceId)
            return (
              <label key={item.interfaceId} className={`${styles.libraryRow} ${added ? styles.libraryRowAdded : ''}`}>
                <Checkbox checked={added || checkedSet.has(item.interfaceId)} disabled={added || saving || uncertainAdd || versionChanged}
                  aria-label={`选择接口 ${item.name || item.path}`}
                  onChange={() => {
                    if (added || uncertainAdd || versionChanged) return
                    setCheckedIds(prev => prev.includes(item.interfaceId)
                      ? prev.filter(id => id !== item.interfaceId) : [...prev, item.interfaceId])
                  }} />
                <div className="min-w-0 grow">
                  <div className={styles.itemHead}>
                    <MethodBadge method={item.method} className={styles.methodBadge} />
                    <strong className="text-xs font-medium text-(--srf-text) [overflow-wrap:anywhere]">{item.name}</strong>
                    {item.tags?.[0] ? <Tag className="m-0">{item.tags[0]}</Tag> : null}
                    {added ? <Tag className="m-0" color="success">已在清单</Tag> : null}
                  </div>
                  <code className="mt-0.5 block font-mono text-[11px] text-(--srf-text-secondary) [overflow-wrap:anywhere]">
                    {item.path} · {item.softwareRepositoryName}
                  </code>
                </div>
              </label>
            )
          }) : (
            <div className="py-10 text-center text-xs text-(--srf-text-secondary)">
              {keyword || repositoryFilter !== 'all' ? '没有匹配的接口，请调整搜索条件。' : '当前范围内暂无可选接口。'}
            </div>
          )}
        </div>
      </div>
    </Modal>
  )
}
