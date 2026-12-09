import { Alert, Button } from 'antd'
import { getErrorMessage } from '@/utils/format'

export function PerfCaseEditorAlerts({ errors, refreshError, refreshing, onRetry, draftConflict }: {
  errors: string[]
  refreshError: Error | null
  refreshing: boolean
  onRetry: () => void
  draftConflict: boolean
}) {
  if (refreshError) return <Alert
    type="error"
    showIcon
    title="读取最新用例失败"
    description={getErrorMessage(refreshError)}
    action={<Button size="small" loading={refreshing} onClick={onRetry}>重新读取</Button>}
  />
  if (draftConflict) return <Alert
    type="warning"
    showIcon
    title="草稿和已保存用例存在冲突"
    description="草稿已保留。可在 YAML 视图复制内容，取消草稿后会载入最新版本。"
  />
  return <Alert
    type="error"
    showIcon
    title={`还有 ${errors.length} 个问题`}
    description={<ul className="m-0 grid gap-0.5 pl-4 text-xs">
      {errors.slice(0, 6).map((error, index) => <li key={`${index}-${error}`}>{error}</li>)}
      {errors.length > 6 ? <li>其余 {errors.length - 6} 个问题请继续检查表单。</li> : null}
    </ul>}
  />
}
