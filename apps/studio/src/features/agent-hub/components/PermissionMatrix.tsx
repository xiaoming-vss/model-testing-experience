import { Alert, Button, Checkbox } from 'antd'
import type { Project } from '@/domain/projects/types'
import { cx } from '@/shared/utils/cx'
import { labels, type Operation, type Pair } from '../api/agent.api'
import { OPERATION_GROUPS, PERMISSION_PRESETS, requiredPermission } from './agentHubMeta'
import {
  agentBetweenWrapGap2Class,
  agentGroupTitleClass,
  agentHeadingSmClass,
  agentMatrixGroupBoxClass,
  agentMatrixGroupGridClass,
  agentMatrixProjectClass,
  agentRowWrapGap15Class,
  agentRowWrapGap2Class,
  agentStackLgClass,
  agentStackSmClass,
} from './agentHubClasses'

type Props = {
  projects: Project[]
  supportedOperations: readonly Operation[]
  pairs: Pair[]
  busy: boolean
  onChange: (updater: (previous: Pair[]) => Pair[]) => void
}

export function PermissionMatrix({
  projects,
  supportedOperations,
  pairs,
  busy,
  onChange,
}: Props) {
  const availableOps = supportedOperations.filter(op => Object.hasOwn(labels, op))
  const visibleGroups = OPERATION_GROUPS
    .map(group => ({
      ...group,
      operations: group.operations.filter(op => availableOps.includes(op)),
    }))
    .filter(group => group.operations.length > 0)

  function applyPreset(project: Project, presetOps: readonly Operation[]) {
    const projectId = project.projectId
    if (!projectId) return
    const allowed = presetOps.filter(
      op => availableOps.includes(op) && Boolean(project.permissions?.includes(requiredPermission(op))),
    )
    onChange(previous => [
      ...previous.filter(pair => pair.projectId !== projectId),
      ...allowed.map(operation => ({ projectId, operation })),
    ])
  }

  return (
    <div className={agentStackLgClass}>
      <div className={agentBetweenWrapGap2Class}>
        <div>
          <h3 className={agentHeadingSmClass}>按项目选择权限</h3>
          <p className="m-0 mt-0.5 text-[12px] text-[var(--srf-text-secondary)]">
            默认全部未勾选，按项目显式授予最小必要权限（已选 {pairs.length} 项）
          </p>
        </div>
      </div>

      {availableOps.some(op => op === 'sprint:create' || op === 'requirement:create') ? (
        <Alert type="warning" showIcon title="创建权限会写入正式项目"
          description="创建迭代和创建需求需分别授权，仅限有写权限的项目。请先检查预览，确认目标和内容后再创建。" />
      ) : null}
      {availableOps.includes('generation:run') ? (
        <Alert
          type="warning"
          showIcon
          title="发起平台生成会消耗项目模型额度"
          description="允许查看可用模型连接名称并生成阶段候选。取消仅限本授权发起的任务，已产生的费用可能无法退回。"
        />
      ) : null}
      {availableOps.includes('generation:external') ? (
        <Alert
          type="warning"
          showIcon
          title="外部生成会将已采用的业务材料交给本地 Agent"
          description="还需勾选同一项目的需求正文、生成图谱和候选正文。完整用例还需功能用例读取权。只提交候选，不自动采用或导入。"
        />
      ) : null}
      {availableOps.includes('generation:self-check') ? (
        <Alert
          type="info"
          showIcon
          title="自检记录对项目内可查看候选的成员可见"
          description="需要需求正文、生成图谱与候选正文权限，完整用例还需功能用例读取权。另选外部生成才可修订，最多连续三轮。最终由用户在平台采用。"
        />
      ) : null}

      <div className={agentStackLgClass}>
        {projects.map(project => {
          const id = project.projectId
          if (!id) return null
          const selectedCount = pairs.filter(pair => pair.projectId === id).length
          const canExecute = Boolean(project.permissions?.includes('execute'))

          return (
            <fieldset key={id} aria-label={project.name} className={agentMatrixProjectClass}>
              <div className="mb-2.5 flex flex-wrap items-center justify-between gap-2 border-b border-[var(--srf-divider)] pb-2">
                <div className={agentRowWrapGap2Class}>
                  <span className="text-[13.5px] font-semibold text-[var(--srf-text)]">
                    {project.name}
                  </span>
                  {!canExecute && !project.permissions?.includes('write') ? <span className="tp-tone-tag tone-slate">仅查看</span> : null}
                  {selectedCount > 0 ? (
                    <span className="tp-tone-tag tone-blue tabular-nums">已选 {selectedCount} 项</span>
                  ) : null}
                </div>
                <div className={agentRowWrapGap15Class}>
                  {PERMISSION_PRESETS.map(preset => (
                    <Button
                      key={preset.id}
                      size="small"
                      disabled={busy}
                      onClick={() => applyPreset(project, preset.operations)}
                    >
                      {preset.label}
                    </Button>
                  ))}
                  {selectedCount > 0 ? (
                    <Button
                      type="text"
                      size="small"
                      disabled={busy}
                      onClick={() => onChange(previous => previous.filter(pair => pair.projectId !== id))}
                    >
                      清空
                    </Button>
                  ) : null}
                </div>
              </div>

              <div className={agentMatrixGroupGridClass}>
                {visibleGroups.map(group => (
                  <div key={group.key} className={agentMatrixGroupBoxClass}>
                    <div className="mb-2 flex items-center justify-between gap-1">
                      <span className={agentGroupTitleClass}>
                        {group.label}
                      </span>
                      {group.risk ? (
                        <span className={cx('tp-tone-tag', 'tone-amber')}>{group.key === 'creation' ? '需写权限' : '需执行权'}</span>
                      ) : null}
                    </div>
                    <div className={agentStackSmClass}>
                      {group.operations.map(op => {
                        const checked = pairs.some(pair => pair.projectId === id && pair.operation === op)
                        const disabled = busy || !project.permissions?.includes(requiredPermission(op))
                        return (
                          <Checkbox
                            key={op}
                            disabled={disabled}
                            checked={checked}
                            onChange={event => onChange(previous => (
                              event.target.checked
                                ? [...previous, { projectId: id, operation: op }]
                                : previous.filter(pair => pair.projectId !== id || pair.operation !== op)
                            ))}
                          >
                            {labels[op]}
                          </Checkbox>
                        )
                      })}
                    </div>
                  </div>
                ))}
              </div>
            </fieldset>
          )
        })}
      </div>
    </div>
  )
}
