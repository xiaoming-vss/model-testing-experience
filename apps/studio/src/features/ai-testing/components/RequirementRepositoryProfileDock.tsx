import { DownOutlined, LoadingOutlined } from '@ant-design/icons'
import { Dropdown, Modal } from 'antd'
import type { MenuProps } from 'antd'
import { CandidateGenerateDock, DockGenerateInlineAction } from './CandidateDockActions'
import { generationTooltipText } from './candidateMeta'
import type { RequirementRepositoryProfileWorkspace } from '../hooks/useRequirementRepositoryProfileWorkspace'

/**
 * 仓库画像的阶段操作 dock：与候选工作区共用紧凑底栏。
 * 查看当前采用画像时提供生成新版本入口；查看未采用候选时提供采用、拒绝与另生成版本入口。
 */
export function RequirementRepositoryProfileDock({
  workspace, selectedId, isCurrent, showRun = false, canAdopt, canDispose, canGenerate = false,
}: {
  workspace: RequirementRepositoryProfileWorkspace
  selectedId: string
  isCurrent: boolean
  showRun?: boolean
  canAdopt: boolean
  canDispose: boolean
  canGenerate?: boolean
}) {
  const { currentProfile, selectedCandidate } = workspace
  const disabledReason = workspace.runDisabledReason
    || (canGenerate ? undefined : '当前角色无此操作权限')

  if (!selectedId || isCurrent) {
    if (!showRun) return null
    return (
      <CandidateGenerateDock
        tooltip={generationTooltipText(false)}
        loading={workspace.start.isPending}
        disabled={Boolean(disabledReason)}
        disabledReason={disabledReason}
        onRun={() => workspace.start.mutate()}
      />
    )
  }

  const rejected = selectedCandidate?.disposition === 'rejected'
  const adoptable = canAdopt && selectedCandidate?.disposition === 'available'
    && Boolean(selectedCandidate.currentAttemptId)
  const menuItems: MenuProps['items'] = canDispose && selectedCandidate?.disposition === 'available'
    ? [{ key: 'reject', label: '拒绝候选' }]
    : []
  function handleMenu({ key }: { key: string }) {
    if (key !== 'reject') return
    Modal.confirm({
      title: '拒绝这个画像候选？',
      okText: '确定',
      cancelText: '取消',
      onOk: () => workspace.dispose.mutate(),
    })
  }

  return (
    <section className="gc-candidate-dock" aria-label="画像候选操作">
      <div className="gc-candidate-dock-head">
        <span className="gc-candidate-dock-label">候选 {selectedId.slice(0, 8)}</span>
        {showRun ? (
          <DockGenerateInlineAction
            tooltip={disabledReason ?? generationTooltipText(false)}
            loading={workspace.start.isPending}
            disabled={Boolean(disabledReason)}
            onClick={() => workspace.start.mutate()}
          />
        ) : (
          <span className="gc-candidate-dock-hint">
            {currentProfile?.candidateId ? '采用后替换当前内容' : '当前无采用内容'}
          </span>
        )}
      </div>
      {rejected ? null : (
        <div className="flex min-h-9 overflow-hidden rounded-lg border border-[var(--button-primary-border)] bg-[var(--button-primary-bg)]">
          <button
            type="button"
            aria-busy={workspace.busy}
            disabled={workspace.busy || !adoptable || !currentProfile || workspace.currentProfileLoading}
            onClick={() => workspace.adopt.mutate()}
            className="inline-flex min-w-0 flex-1 cursor-pointer items-center justify-center gap-1.5 border-0 bg-transparent px-3 text-[13px] font-semibold text-[var(--button-primary-text)] transition-colors enabled:hover:bg-[var(--button-primary-hover-bg)] disabled:cursor-not-allowed disabled:text-[var(--button-disabled-text)]"
          >
            {workspace.adopt.isPending ? <LoadingOutlined aria-hidden /> : null}采用
          </button>
          <Dropdown trigger={['click']} placement="topRight" disabled={workspace.busy || !menuItems.length}
            menu={{ items: menuItems, onClick: handleMenu }}>
            <button
              type="button"
              aria-label="更多操作"
              aria-haspopup="menu"
              disabled={workspace.busy || !menuItems.length}
              className="inline-flex w-9 flex-none cursor-pointer items-center justify-center border-0 border-l border-[var(--button-primary-border)] bg-transparent text-[11px] text-[var(--button-primary-text)] transition-colors enabled:hover:bg-[var(--button-primary-hover-bg)] disabled:cursor-not-allowed disabled:text-[var(--button-disabled-text)]"
            >
              <DownOutlined aria-hidden />
            </button>
          </Dropdown>
        </div>
      )}
    </section>
  )
}
