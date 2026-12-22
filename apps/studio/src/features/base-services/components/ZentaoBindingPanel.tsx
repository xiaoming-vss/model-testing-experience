import { normalizeInstanceUrl } from '@/shared/utils/normalizeInstanceUrl'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import { sharedServicesApi } from '../api/sharedServices.api'
import { zentaoMcpApi } from '../api/zentaoMcp.api'
import { useProjectAccess } from '@/domain/projects/hooks/useProjectAccess'
import { LinkOutlined } from '@ant-design/icons'
import { Alert, Checkbox, Modal, Popconfirm, Select, Space, Tag, Typography } from 'antd'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useState } from 'react'
import { api, listItems, type ZentaoBinding } from '@/services/api'
import { mapRemoteOptions } from '../utils/zentaoRemoteOptions'
import { message } from '@/shared/utils/feedback'
import { formatTime, getErrorMessage } from '@/utils/format'

const { Text, Title } = Typography

function getBindingId(binding: ZentaoBinding) {
  return binding.bindingId ?? ''
}

function getBindingRemoteResourceId(binding?: ZentaoBinding) {
  return binding?.remoteResourceId ?? ''
}

function getBindingRemoteName(binding?: ZentaoBinding) {
  return binding?.remoteNameSnapshot ?? ''
}

function getBindingBoundAt(binding?: ZentaoBinding) {
  return binding?.boundAt ?? binding?.createdAt
}

function getCurrentZentaoBinding(bindings?: ZentaoBinding[]) {
  return (bindings ?? []).find((binding) => binding.provider === 'zentao' && binding.status === 'active')
}

function getBindingStatusText(status?: string) {
  if (!status) return '-'
  if (status === 'active') return '已绑定'
  if (status === 'disabled') return '已停用'
  return status
}

export function ZentaoBindingSummary({ projectId }: { projectId: string }) {
  const bindingsQuery = useQuery({
    queryKey: ['projectBindings', projectId],
    queryFn: () => api.getProjectBindings(projectId),
    enabled: Boolean(projectId),
  })
  const currentBinding = useMemo(() => getCurrentZentaoBinding(listItems(bindingsQuery.data)), [bindingsQuery.data])

  if (bindingsQuery.isPending) return <Text type="secondary">加载绑定信息…</Text>
  if (bindingsQuery.isError) return <Text type="danger">绑定信息加载失败</Text>
  if (!currentBinding) return <Text type="secondary">未绑定项目</Text>
  return (
    <div className="settingsDetails mt-3 flex flex-col gap-1.5">
      <div className="settingsLine flex items-start justify-between gap-3">
        <Text className="settingsName min-w-0 [overflow-wrap:anywhere]">
          {getBindingRemoteName(currentBinding) || getBindingRemoteResourceId(currentBinding)}
        </Text>
        <Tag className="shrink-0" color={currentBinding.status === 'active' ? 'success' : 'default'}>
          {getBindingStatusText(currentBinding.status)}
        </Tag>
      </div>
      <Text type="secondary">项目 ID：{getBindingRemoteResourceId(currentBinding) || '-'}</Text>
    </div>
  )
}

export function ZentaoBindingModal({
  open,
  onClose,
  projectId,
  title = '绑定禅道项目',
}: {
  open: boolean
  onClose: () => void
  projectId: string
  title?: string
}) {
  const queryClient = useQueryClient()
  const { can } = useProjectAccess(projectId)
  const [selectedMcpId, setSelectedMcpId] = useState<string>()
  const [confirmInstanceSwitch, setConfirmInstanceSwitch] = useState(false)
  const [mcpChanged, setMcpChanged] = useState(false)
  const [remoteProjectId, setRemoteProjectId] = useState<string>()

  const mcpQuery = useQuery({
    queryKey: ['sharedServices', projectId, 'mcp'],
    queryFn: () => sharedServicesApi.list(projectId, 'mcp'),
    enabled: open && Boolean(projectId),
  })
  const bindingsQuery = useQuery({
    queryKey: ['projectBindings', projectId],
    queryFn: () => api.getProjectBindings(projectId),
    enabled: open && Boolean(projectId),
  })
  const zentaoBindings = useMemo(
    () => listItems(bindingsQuery.data).filter((binding) => binding.provider === 'zentao' && binding.status === 'active'),
    [bindingsQuery.data],
  )
  const currentBinding = zentaoBindings[0]

  const mcps = listItems(mcpQuery.data).filter(service => service.templateId === 'zentao')
  const legacyMatches = mcps.filter(service => currentBinding?.instanceUrl && normalizeInstanceUrl(service.zentaoInstanceUrl || '') === normalizeInstanceUrl(currentBinding.instanceUrl))
  const inheritedMcpId = currentBinding?.mcpServiceId || (mcps.length === 1 ? mcps[0].serviceId : legacyMatches.length === 1 ? legacyMatches[0].serviceId : undefined)
  const effectiveMcpId = selectedMcpId || inheritedMcpId
  const mcp = mcps.find(service => service.serviceId === effectiveMcpId)
  const instanceSwitch = Boolean(
    currentBinding?.instanceUrl
    && mcp?.zentaoInstanceUrl
    && normalizeInstanceUrl(currentBinding.instanceUrl) !== normalizeInstanceUrl(mcp.zentaoInstanceUrl),
  )
  const mcpReason = !mcp
    ? (mcps.length === 0
      ? '请先在基础服务 → MCP 中配置禅道 MCP'
      : effectiveMcpId
        ? '项目绑定所选 MCP 已不存在，请重新选择'
        : '请选择项目使用的禅道 MCP')
    : !mcp.zentaoInstanceUrl
      ? (mcp.instanceError || '无法从 MCP 读取禅道实例，请检查 MCP 服务')
      : mcp.authorization.status !== 'authorized'
        ? '请在基础服务 → MCP 中配置本人的 Token'
        : ''
  const mcpReady = Boolean(mcp && !mcpReason && bindingsQuery.isSuccess)
  const projectsQuery = useQuery({
    queryKey: ['zentaoMcpProjects', projectId, mcp?.serviceId, mcp?.authorization.connectionId, mcp?.authorization.lastAuthAt],
    queryFn: () => zentaoMcpApi.resources(projectId, 'projects', undefined, mcp?.serviceId),
    enabled: open && mcpReady,
  })

  const projectOptions = useMemo(() => {
    const options = mapRemoteOptions(projectsQuery.data?.items)
    const currentProjectId = getBindingRemoteResourceId(currentBinding)
    if (!currentProjectId || options.some((option) => option.value === currentProjectId)) return options
    const currentProjectName = getBindingRemoteName(currentBinding) || currentProjectId
    return [
      {
        label: `${currentProjectName}${currentProjectName !== currentProjectId ? ` (${currentProjectId})` : ''}`,
        value: currentProjectId,
      },
      ...options,
    ]
  }, [currentBinding, projectsQuery.data?.items])

  useEffect(() => {
    setRemoteProjectId(undefined)
    setSelectedMcpId(undefined)
    setConfirmInstanceSwitch(false)
    setMcpChanged(false)
  }, [open, projectId])

  useEffect(() => {
    if (!open || remoteProjectId || mcpChanged) return
    const currentProjectId = getBindingRemoteResourceId(currentBinding)
    if (currentProjectId) setRemoteProjectId(currentProjectId)
  }, [currentBinding, mcpChanged, open, remoteProjectId])

  function refreshBindingQueries() {
    for (const key of ['projectBindings', 'sprints', 'requirementsPool', 'bugZentaoPush']) {
      void queryClient.invalidateQueries({ queryKey: [key] })
    }
  }

  const saveBindingMutation = useMutation({
    mutationFn: async () => {
      if (!mcpReady) throw new Error(mcpReason)
      if (!remoteProjectId) throw new Error('请选择要绑定的禅道项目')
      if (instanceSwitch && !confirmInstanceSwitch) throw new Error('请勾选确认清除旧关联')
      if (!can('manage')) throw new Error('仅项目所有者可修改绑定')
      if (currentBinding && getBindingId(currentBinding)) {
        return api.updateProjectBinding(projectId, getBindingId(currentBinding), {
          remoteResourceId: remoteProjectId,
          mcpServiceId: mcp?.serviceId,
          confirmInstanceSwitch,
        })
      }
      return api.createProjectBinding(projectId, {
        provider: 'zentao',
        remoteResourceId: remoteProjectId,
        mcpServiceId: mcp?.serviceId,
      })
    },
    onSuccess: () => {
      message.success(currentBinding ? '禅道绑定已更新' : '禅道绑定已创建')
      refreshBindingQueries()
      onClose()
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  const deleteBindingMutation = useMutation({
    mutationFn: async () => {
      for (const binding of zentaoBindings) {
        const bindingId = getBindingId(binding)
        if (bindingId) await api.deleteProjectBinding(projectId, bindingId)
      }
    },
    onSuccess: () => {
      message.success('禅道绑定已解绑')
      refreshBindingQueries()
    },
    onError: (error) => message.error(getErrorMessage(error)),
  })

  return (
    <Modal
      width={760}
      mask={{ closable: false }}
      centered
      styles={{
        container: {
          maxWidth: 'calc(100vw - 24px)',
          border: '1px solid var(--tp-border-soft)',
          borderRadius: 16,
          background: 'linear-gradient(180deg, var(--app-glass-surface-98), var(--app-testing-card-gradient-end)), var(--app-surface)',
          boxShadow: 'inset 0 1px 0 var(--app-glass-highlight-72), 0 20px 48px var(--app-service-card-shadow)',
        },
        header: { padding: '18px 20px 0', background: 'transparent' },
        title: { color: 'var(--tp-text)', fontSize: 15, lineHeight: '22px', fontWeight: 600 },
        body: { padding: '18px 20px 20px', display: 'flex', flexDirection: 'column', gap: 14 },
      }}
      title={(
        <Space size={8}>
          <LinkOutlined />
          <span>{title}</span>
        </Space>
      )}
      open={open}
      onCancel={onClose}
      footer={null}
      destroyOnHidden
    >
      <div className="head flex flex-wrap items-center justify-between gap-4">
        <Title level={5} className="mb-0 text-[15px] leading-[22px]">当前绑定</Title>
        {currentBinding ? (
          <Space size={8} wrap className="current min-w-0 justify-start [&_.ant-typography]:text-[13px] [&_.ant-typography]:leading-5">
            <Tag color="blue">{getBindingRemoteName(currentBinding) || getBindingRemoteResourceId(currentBinding) || '-'}</Tag>
            <Text type="secondary">ID：{getBindingRemoteResourceId(currentBinding) || '-'}</Text>
            <Text type="secondary">状态：{getBindingStatusText(currentBinding.status)}</Text>
            <Text type="secondary">绑定时间：{formatTime(getBindingBoundAt(currentBinding))}</Text>
            <Popconfirm title="确认解绑当前禅道对象？" disabled={!can('manage')} onConfirm={() => deleteBindingMutation.mutate()}>
              <ProjectActionButton action="manage" projectId={projectId} danger size="small" loading={deleteBindingMutation.isPending}>
                解绑
              </ProjectActionButton>
            </Popconfirm>
          </Space>
        ) : (
          <Text type="secondary">当前未绑定禅道对象</Text>
        )}
      </div>

      {mcpQuery.error ? <Alert showIcon type="error" title={getErrorMessage(mcpQuery.error)} /> : null}
      {!projectId ? <Alert showIcon type="info" title="请先选择项目" /> : null}
      {bindingsQuery.error ? <Alert showIcon type="error" title={getErrorMessage(bindingsQuery.error)} /> : null}
      {projectsQuery.error ? <Alert showIcon type="error" title={getErrorMessage(projectsQuery.error)} /> : null}

      <div className="formRow flex flex-wrap items-center gap-2.5">
        <Text>项目 MCP 服务</Text>
        <Select
          className="w-[220px] min-w-0 flex-1 max-[680.01px]:w-full"
          aria-label="项目 MCP 服务"
          value={effectiveMcpId}
          loading={mcpQuery.isLoading}
          placeholder="选择项目使用的禅道 MCP"
          disabled={!can('manage')}
          showSearch
          optionFilterProp="label"
          options={mcps.map(service => ({ value: service.serviceId, label: `${service.name} · ${service.zentaoInstanceUrl || service.baseUrl}` }))}
          onChange={(value: string) => {
            setSelectedMcpId(value)
            setMcpChanged(true)
            setConfirmInstanceSwitch(false)
            setRemoteProjectId(undefined)
          }}
        />
      </div>
      {instanceSwitch && (
        <Alert
          showIcon
          type="warning"
          title="更换禅道实例将清除旧关联"
          description={(
            <Checkbox checked={confirmInstanceSwitch} onChange={event => setConfirmInstanceSwitch(event.target.checked)}>
              我确认切换禅道并清除本项目原有的禅道绑定、缺陷号及推送关联；平台数据和远端数据保留。
            </Checkbox>
          )}
        />
      )}
      {!mcpQuery.isLoading && mcpReason && <Alert showIcon type="info" title={mcpReason} action={<a href="/base-services?tab=mcp">前往配置</a>} />}
      {mcp && <Text type="secondary">当前服务：{mcp.name} · {mcp.zentaoInstanceUrl || '实例地址未确认'} · 使用本人授权</Text>}
      {mcpReady && (
        <div className="formRow flex flex-wrap items-center gap-2.5">
          <Select
            className="w-[220px] max-[680.01px]:w-full"
            aria-label="禅道项目"
            loading={projectsQuery.isLoading}
            value={remoteProjectId}
            placeholder="选择禅道项目"
            options={projectOptions}
            onChange={(nextProjectId: string) => {
              setRemoteProjectId(nextProjectId)
            }}
            showSearch
            optionFilterProp="label"
          />
          <ProjectActionButton
            action="manage"
            projectId={projectId}
            type="primary"
            className="action-btn-save max-[680.01px]:w-full"
            loading={saveBindingMutation.isPending}
            disabled={!can('manage') || !mcpReady || !remoteProjectId || (instanceSwitch && !confirmInstanceSwitch) || projectsQuery.isError}
            onClick={() => saveBindingMutation.mutate()}
          >
            {currentBinding ? '重新绑定' : '绑定'}
          </ProjectActionButton>
        </div>
      )}
    </Modal>
  )
}
