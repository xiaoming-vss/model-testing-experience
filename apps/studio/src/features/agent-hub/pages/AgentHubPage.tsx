import { useState } from 'react'
import { Alert, Button, Modal, Typography } from 'antd'
import { useQuery } from '@tanstack/react-query'
import { useLocation, useNavigate } from 'react-router-dom'
import type { Project } from '@/domain/projects/types'
import { ListSurface } from '@/shared/components/ListSurface'
import { message } from '@/shared/utils/feedback'
import '@/shared/styles/surface-tokens.css'
import '@/shared/styles/list-table.css'
import { agentApi, type Operation, type Pair } from '../api/agent.api'
import { AgentHubSidebar } from '../components/AgentHubSidebar'
import { AuditLogsSection } from '../components/AuditLogsSection'
import { GrantCardsSection } from '../components/GrantCardsSection'
import { DeviceApprovalSection, PatIssuanceSection } from '../components/GrantIssuanceSections'
import {
  agentHubGridClass,
  agentHubPageClass,
  agentSecondaryTextClass,
  agentToolbarLeftClass,
} from '../components/agentHubClasses'
import { INITIAL_OPERATIONS, type AgentHubSection } from '../components/agentHubMeta'
import { InstallGuide } from './InstallGuide'
import { UsageGuide } from './UsageGuide'

type Props = { projects: Project[]; userName?: string }

function InstallSection({ actions }: { actions: readonly Operation[] }) {
  return (
    <ListSurface
      ariaLabelledBy="agent-install-title"
      toolbar={(
        <div className="tp-list-toolbar">
          <div className={agentToolbarLeftClass}>
            <h2 id="agent-install-title" className="tp-list-title">安装指南</h2>
            <span className={agentSecondaryTextClass}>下载并校验私有发行 CLI，完成站点连接与 Agent 内置技能安装</span>
          </div>
        </div>
      )}
    >
      <InstallGuide
        createSprint={actions.includes('sprint:create')}
        createRequirement={actions.includes('requirement:create')}
        review={actions.includes('generation:self-check')}
        external={actions.includes('generation:external')}
        platform={actions.includes('generation:run')}
        generation={actions.includes('generation:read')}
      />
    </ListSurface>
  )
}

export function AgentHubPage({ projects, userName }: Props) {
  const { pathname } = useLocation()
  const navigate = useNavigate()
  const [selected, setSelected] = useState<AgentHubSection>('grants')
  const section = pathname.endsWith('/usage') ? 'usage' : pathname.endsWith('/authorize') ? 'device' : selected
  const [page, setPage] = useState(1)
  const [busy, setBusy] = useState(false)
  const [name, setName] = useState('')
  const [days, setDays] = useState(7)
  const [secret, setSecret] = useState('')

  const grants = useQuery({
    queryKey: ['agent-grants', userName, section === 'grants' ? page : 1],
    queryFn: () => agentApi.grants(section === 'grants' ? page : 1),
    enabled: Boolean(userName),
    gcTime: 0,
  })
  const audit = useQuery({
    queryKey: ['agent-audit', userName, page],
    queryFn: () => agentApi.audit(page),
    enabled: section === 'audit' && Boolean(userName),
    gcTime: 0,
  })

  function openSection(next: AgentHubSection) {
    setPage(1)
    if (next === 'usage') {
      navigate('/agent-hub/usage')
    } else {
      setSelected(next)
      if (pathname !== '/agent-hub') navigate('/agent-hub')
    }
  }

  async function perform(task: () => Promise<void>) {
    setBusy(true)
    try { await task() } catch { message.error('操作失败，请检查设备码、有效期和项目权限后重试') } finally { setBusy(false) }
  }

  function finishGrant() {
    openSection('grants')
    void grants.refetch()
  }

  function decideDevice(requestId: string, pairs?: Pair[]) {
    return perform(async () => {
      await agentApi.decide(requestId, pairs)
      message.success(pairs ? '已批准，请回到终端完成登录' : '已拒绝设备请求')
      finishGrant()
    })
  }

  function createPat(pairs: Pair[]) {
    return perform(async () => {
      const result = await agentApi.create(name.trim(), pairs, days)
      setSecret(result.pat)
      setName('')
      finishGrant()
    })
  }

  const actions = grants.data?.supportedOperations ?? INITIAL_OPERATIONS
  const enabled = grants.data?.enabled
  const grantItems = grants.data?.items ?? []
  const activeGrantCount = grantItems.filter(item => item.active).length
  const resolveProjectName = (id: string) => projects.find(p => p.projectId === id)?.name ?? id
  const disabledPilotNotice = enabled === false ? (
    <div className="px-4 pt-3"><Alert type="warning" showIcon title="试点未启用，请联系维护者配置可信站点。仍可撤销已有授权。" /></div>
  ) : null

  return (
    <div className={agentHubPageClass}>
      <div className={agentHubGridClass}>
        <AgentHubSidebar
          activeSection={section}
          onSelect={openSection}
          userName={userName}
          enabled={enabled}
          activeGrantCount={grants.data ? activeGrantCount : undefined}
          busy={busy}
        />
        {section === 'grants' ? (
          <GrantCardsSection
            items={grantItems} isFetching={grants.isFetching} isError={grants.isError} enabled={enabled}
            hasMore={Boolean(grants.data?.hasMore)} page={page} busy={busy} resolveProjectName={resolveProjectName}
            onPageChange={setPage} onRefresh={() => void grants.refetch()} onNavigate={openSection}
            onRevoke={grantId => perform(async () => { await agentApi.revoke(grantId); await grants.refetch() })}
          />
        ) : null}
        {section === 'device' ? (
          <DeviceApprovalSection
            key={userName} projects={projects} userName={userName} enabled={enabled} busy={busy}
            notices={disabledPilotNotice} perform={perform} onDecide={decideDevice}
          />
        ) : null}
        {section === 'pat' ? (
          <PatIssuanceSection
            projects={projects} supportedOperations={actions} userName={userName} enabled={enabled} busy={busy}
            key={userName} name={name} days={days} notices={disabledPilotNotice} onNameChange={setName}
            onDaysChange={setDays} onCreate={createPat}
          />
        ) : null}
        {section === 'audit' ? (
          <AuditLogsSection
            items={audit.data?.items ?? []} isFetching={audit.isFetching} isError={audit.isError}
            hasMore={Boolean(audit.data?.hasMore)} page={page} onPageChange={setPage} onRefresh={() => void audit.refetch()}
          />
        ) : null}
        {section === 'usage' ? <UsageGuide onSelect={openSection} /> : null}
        {section === 'install' ? <InstallSection actions={actions} /> : null}
      </div>

      <Modal
        title="令牌仅展示一次，请立即保存"
        open={Boolean(secret)}
        onCancel={() => setSecret('')}
        footer={<Button type="primary" onClick={() => setSecret('')}>已安全保存</Button>}
        destroyOnHidden
      >
        <Typography.Paragraph copyable className="break-all font-mono">{secret}</Typography.Paragraph>
      </Modal>
    </div>
  )
}
