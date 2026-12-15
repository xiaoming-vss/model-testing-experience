import { ApiOutlined } from '@ant-design/icons'
import { Button, Empty } from 'antd'
import { RepositoryProfileReportView } from './RepositoryProfileReportView'
import type { RequirementRepositoryProfileWorkspace } from '../hooks/useRequirementRepositoryProfileWorkspace'

/** 仓库画像阅读态：正文只展示当前选中候选，标题与状态由页面标题栏承载。 */
export function RequirementRepositoryProfileReading({
  workspace,
  onOpenInterfaceMatch,
}: {
  workspace: RequirementRepositoryProfileWorkspace
  onOpenInterfaceMatch?: () => void
}) {
  const selectedProfileView = workspace.selectedProfileView
  return (
    <div className="gc-workspace">
      <div className="gc-reading-body">
        <div className="gc-artifact-scroll is-profile-reading">
          {workspace.candidateViewsLoading ? (
            <Empty description="正在读取画像候选" image={Empty.PRESENTED_IMAGE_SIMPLE} />
          ) : selectedProfileView?.profile ? (
            <RepositoryProfileReportView
              profile={selectedProfileView.profile}
              candidateLabel={selectedProfileView.label}
              generatedAt={selectedProfileView.createdAt}
            />
          ) : selectedProfileView?.resultYaml ? (
            <pre className="ai-task-code-block repository-profile-raw max-h-[60vh] overflow-auto">{selectedProfileView.resultYaml}</pre>
          ) : (
            <div className="gc-profile-reading-empty flex min-h-[320px] flex-col items-center justify-center gap-3 px-6 text-center">
              <Empty
                description="暂无可查看的画像候选"
                image={Empty.PRESENTED_IMAGE_SIMPLE}
              />
              {onOpenInterfaceMatch ? (
                <div className="flex flex-col items-center gap-2">
                  <p className="m-0 max-w-[380px] text-[12px] leading-[1.6] text-[var(--app-surface-text-muted)]">
                    未生成仓库画像不阻断接口匹配，可直接前往接口匹配按需求关联仓库的接口库目录捕获接口。
                  </p>
                  <Button size="small" icon={<ApiOutlined aria-hidden />} onClick={onOpenInterfaceMatch}>
                    前往接口匹配
                  </Button>
                </div>
              ) : null}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
