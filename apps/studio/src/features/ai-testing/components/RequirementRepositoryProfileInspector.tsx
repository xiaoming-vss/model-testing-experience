import { CheckOutlined, ClockCircleOutlined, InfoCircleOutlined, ThunderboltOutlined } from '@ant-design/icons'
import { Alert, Button, Pagination, Spin, Tooltip } from 'antd'
import { createPortal } from 'react-dom'
import { useProjectAccessContext } from '@/domain/projects/hooks/projectAccessContext'
import { cx } from '@/shared/utils/cx'
import { formatCompactTime, getErrorMessage } from '@/utils/format'
import candidateStyles from '../styles/candidate-workspace.module.css'
import { RequirementRepositoryProfileDock } from './RequirementRepositoryProfileDock'
import type { RequirementRepositoryProfileWorkspace } from '../hooks/useRequirementRepositoryProfileWorkspace'
import type { RepositoryProfileCandidateView } from '../types'

/**
 * 仓库画像阶段侧栏。
 * 与候选工作区共用同一套卡片：聚焦卡 / 当前采用入口 / 其他候选磁贴 / 来源与依据 /
 * 最近生成 / 贴底生成卡；采用与拒绝挂在 inspector 底部的操作 dock。
 */
export function RequirementRepositoryProfileInspector({
  workspace, showRun = false, actionContainer, canAdopt, canDispose, canGenerate,
}: {
  workspace: RequirementRepositoryProfileWorkspace
  showRun?: boolean
  actionContainer?: HTMLElement | null
  canAdopt?: boolean
  canDispose?: boolean
  canGenerate?: boolean
}) {
  const access = useProjectAccessContext()
  const allowAdopt = canAdopt ?? Boolean(access?.can('review'))
  const allowDispose = canDispose ?? Boolean(access?.can('write'))
  const allowGenerate = canGenerate ?? Boolean(access?.can('execute'))
  const { candidateViews, currentProfile, selectedCandidate, selectedProfileView } = workspace
  const selectedId = selectedProfileView?.candidateId ?? ''
  const isCurrent = Boolean(selectedId) && selectedId === currentProfile?.candidateId
  const selectedTime = selectedProfileView?.createdAt ? formatCompactTime(selectedProfileView.createdAt) : ''
  const currentView = candidateViews.find(item => item.candidateId === currentProfile?.candidateId)
  const others = candidateViews.filter(item =>
    item.candidateId !== currentProfile?.candidateId && item.candidateId !== selectedId)
  const recent = [...candidateViews]
    .sort((left, right) => right.createdAt.localeCompare(left.createdAt))
    .slice(0, 3)
  const materialLabel = workspace.profileCandidateMode && selectedProfileView
    ? '已冻结，采用时核对'
    : selectedProfileView ? '未记录' : workspace.currentMaterialAvailable ? '当前已采用' : '未记录'
  const dock = <RequirementRepositoryProfileDock workspace={workspace} selectedId={selectedId}
    isCurrent={isCurrent} canAdopt={allowAdopt} canDispose={allowDispose} />

  return <>
    <div className={cx(candidateStyles.scope, 'flex flex-col')}>
      {workspace.personalLlm.dialog}
      {workspace.personalGitlab.dialog}
      {workspace.currentProfileError ? (
        <Alert showIcon type="error" title={`当前画像读取失败：${getErrorMessage(workspace.currentProfileError)}`} />
      ) : null}
      <ProfileFocus isCurrent={isCurrent} selectedId={selectedId}
        selectedTime={selectedTime} materialLabel={materialLabel}
        rejected={selectedCandidate?.disposition === 'rejected'} />
      {!isCurrent && currentProfile?.candidateId ? (
        <button type="button" className="gc-candidate-adopted" aria-label="查看当前采用的仓库画像"
          onClick={() => workspace.setSelectedCandidateId(currentProfile.candidateId!)}>
          <span className="gc-candidate-adopted-main">
            <span className="gc-candidate-adopted-label"><CheckOutlined aria-hidden />当前采用</span>
            <span className="gc-candidate-adopted-id">
              <span className="gc-candidate-mono">{currentProfile.candidateId.slice(0, 8)}</span>
            </span>
            {currentView?.createdAt
              ? <span className="gc-candidate-adopted-time">{formatCompactTime(currentView.createdAt)}</span>
              : null}
          </span>
          <span className="gc-candidate-adopted-action">查看</span>
        </button>
      ) : null}
      <ProfileCandidates workspace={workspace} others={others} />
      <ProfileInfo workspace={workspace} materialLabel={materialLabel} recent={recent} />
      {showRun ? <ProfileGenerate workspace={workspace} canGenerate={allowGenerate} /> : null}
    </div>
    {actionContainer ? createPortal(dock, actionContainer) : dock}
  </>
}

function ProfileFocus({ isCurrent, selectedId, selectedTime, materialLabel, rejected }: {
  isCurrent: boolean
  selectedId: string
  selectedTime: string
  materialLabel: string
  rejected: boolean
}) {
  return (
    <section className="gc-candidate-focus" aria-label="当前查看">
      <div className="gc-candidate-focus-head">
        <span className={cx('gc-candidate-focus-kind', isCurrent && 'is-current')}>
          <span aria-hidden="true" />{isCurrent ? '当前采用' : '候选'}
        </span>
        <span className="gc-candidate-focus-id">
          {selectedId ? <span className="gc-candidate-mono">{selectedId.slice(0, 8)}</span> : '—'}
        </span>
        {rejected ? <span className="gc-candidate-pill is-danger">已拒绝</span> : null}
      </div>
      <div className="gc-candidate-focus-meta">
        {isCurrent
          ? `当前采用内容${selectedTime ? ` · ${selectedTime}` : ''}`
          : selectedTime ? `${selectedTime} · 未采用` : '未采用'}
      </div>
      <div className="gc-candidate-focus-tools"><span /></div>
      <div className="gc-candidate-source">
        <span className="gc-candidate-source-prefix">基于</span>
        <span className="gc-trace-chip">材料整理<b>{materialLabel}</b></span>
        <span className="gc-candidate-source-prefix">产出</span>
      </div>
    </section>
  )
}

function ProfileCandidates({ workspace, others }: {
  workspace: RequirementRepositoryProfileWorkspace
  others: RepositoryProfileCandidateView[]
}) {
  return (
    <section className="gc-candidate-candidates" aria-label="候选版本">
      <div className="gc-candidate-section-head">
        <h3>其他候选</h3>
        <span>{workspace.candidateViewsLoading ? '' : `${others.length} 个`}</span>
      </div>
      {workspace.candidateViewsLoading ? <Spin size="small" /> : null}
      {workspace.candidateViewsError ? (
        <Alert showIcon type="error" title="候选读取失败" description={getErrorMessage(workspace.candidateViewsError)}
          action={<Button size="small" onClick={workspace.refresh}>重试</Button>} />
      ) : null}
      {others.length ? (
        <div className="gc-candidate-grid" role="group" aria-label="选择仓库画像候选">
          {others.map(item => {
            const state = workspace.candidateSummaries.find(summary => summary.candidateId === item.candidateId)?.disposition
            return (
              <button key={item.candidateId} type="button" className="gc-candidate-tile"
                title={`候选 ${item.candidateId.slice(0, 8)}`}
                onClick={() => workspace.setSelectedCandidateId(item.candidateId)}>
                <span className="gc-candidate-tile-name">候选 {item.candidateId.slice(0, 8)}</span>
                <span className="gc-candidate-tile-meta">生成 · {formatCompactTime(item.createdAt)}</span>
                {state === 'rejected' ? <span className="gc-candidate-tile-state">已拒绝</span> : null}
              </button>
            )
          })}
        </div>
      ) : !workspace.candidateViewsLoading ? (
        <p className="gc-candidate-empty">暂无其他候选，生成后会显示在这里。</p>
      ) : null}
      {workspace.candidateTotal > workspace.candidatePageSize ? (
        <Pagination size="small" current={workspace.candidatePage} pageSize={workspace.candidatePageSize}
          total={workspace.candidateTotal} showSizeChanger={false} onChange={workspace.setCandidatePage} />
      ) : null}
    </section>
  )
}

function ProfileInfo({ workspace, materialLabel, recent }: {
  workspace: RequirementRepositoryProfileWorkspace
  materialLabel: string
  recent: RepositoryProfileCandidateView[]
}) {
  const bindingNames = workspace.bindings.map(binding => binding.softwareRepositoryName).join('、')
  return (
    <div className="gc-candidate-info-group">
      <section className="gc-candidate-info-card" aria-label="来源与依据">
        <div className="gc-candidate-info-head"><InfoCircleOutlined aria-hidden />来源与依据</div>
        <div className="gc-candidate-info-row"><span>来源</span><strong>材料整理</strong></div>
        <div className="gc-candidate-info-row"><span>材料整理</span><strong>{materialLabel}</strong></div>
        <div className="gc-candidate-info-row">
          <span>关联软件仓库</span>
          <strong title={bindingNames}>
            {workspace.bindingsLoading ? '读取中…' : workspace.bindings.length ? `${workspace.bindings.length} 个` : '未关联'}
          </strong>
        </div>
      </section>
      {recent.length ? (
        <section className="gc-candidate-info-card" aria-label="最近生成">
          <div className="gc-candidate-info-head"><ClockCircleOutlined aria-hidden />最近生成</div>
          {recent.map(item => (
            <div className="gc-candidate-activity-row" key={item.candidateId}>
              <span className="gc-candidate-activity-time">{formatCompactTime(item.createdAt)}</span>
              <span className="gc-candidate-activity-mode">生成</span>
              <span className="gc-candidate-activity-id">{item.candidateId.slice(0, 8)}</span>
              {item.candidateId === workspace.currentProfile?.candidateId
                ? <span className="gc-candidate-activity-current">当前</span>
                : null}
            </div>
          ))}
        </section>
      ) : null}
    </div>
  )
}

function ProfileGenerate({ workspace, canGenerate }: {
  workspace: RequirementRepositoryProfileWorkspace
  canGenerate: boolean
}) {
  const disabledReason = workspace.runDisabledReason
    || (canGenerate ? undefined : '当前角色无此操作权限')
  return (
    <div className="gc-candidate-generate is-sidebar">
      <p className="gc-candidate-note">生成结果先进入候选，确认采用后用于下游。</p>
      <section className="gc-candidate-gen-card" aria-label="生成新版本">
        <div className="gc-candidate-gen-head">
          <span className="gc-candidate-gen-icon"><ThunderboltOutlined aria-hidden /></span>
          <div className="gc-candidate-gen-copy">
            <strong>生成新版本</strong>
            <span>基于当前输入生成，已有内容会保留</span>
          </div>
          <Tooltip title={disabledReason}>
            <span>
              <Button size="small" loading={workspace.start.isPending} disabled={Boolean(disabledReason)}
                onClick={() => workspace.start.mutate()}>
                开始生成
              </Button>
            </span>
          </Tooltip>
        </div>
      </section>
    </div>
  )
}
