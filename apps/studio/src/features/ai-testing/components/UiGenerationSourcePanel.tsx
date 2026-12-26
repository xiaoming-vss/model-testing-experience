import { Button } from 'antd'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import type { UiGenerationSourceOptionsState } from '../hooks/useUiGenerationSourceOptions'
import { uiRecordingSource } from '../utils/uiGenerationSource'

export function UiGenerationSourcePanel({
  projectId,
  sourceOptions,
  canWrite,
  busy,
  onOpenProfile,
  onOpenCandidate,
}: {
  projectId?: string
  sourceOptions: UiGenerationSourceOptionsState
  canWrite: boolean
  busy: boolean
  onOpenProfile?: () => void
  onOpenCandidate: () => void
}) {
  const { repository } = uiRecordingSource(sourceOptions.data)
  const note = sourceOptions.loading ? '正在读取仓库画像…'
    : sourceOptions.error ? '仓库画像读取失败，仍可使用纯浏览器模式录制。'
      : repository ? '前端仓库为可选参考，可在录制时关闭。' : '暂无可用前端仓库，可直接使用纯浏览器模式录制。'

  return (
    <section className="gc-inspector-section gc-inspector-source" aria-label="UI 测试生成摘要">
      <h3>UI 录制生成</h3>
      <p className="m-0 text-xs">选择正式功能用例和 UI 测试环境，录制操作并独立回放。</p>
      <p role="status" className="m-0 text-xs text-[var(--app-surface-text-muted)]">{note}</p>
      {repository && <div className="break-all text-xs">
        <span>{repository.pathWithNamespace}</span> · {repository.branch} · <span title={repository.commit}>{repository.commit.slice(0, 12)}</span>
      </div>}
      {busy && <p className="m-0 text-xs">UI 测试运行中</p>}
      {canWrite ? (
        <div className="ui-source-summary-actions mt-3 flex flex-col gap-1.5">
          <ProjectActionButton projectId={projectId} action="execute" type="primary" disabled={busy} onClick={onOpenCandidate}>
            打开录制生成工作区
          </ProjectActionButton>
          {Boolean(sourceOptions.error) && sourceOptions.reload && <Button type="link" size="small" onClick={sourceOptions.reload}>重试读取仓库画像</Button>}
          {!sourceOptions.loading && !sourceOptions.error && !repository && onOpenProfile && <Button type="link" size="small" onClick={onOpenProfile}>去生成仓库画像</Button>}
        </div>
      ) : null}
    </section>
  )
}
