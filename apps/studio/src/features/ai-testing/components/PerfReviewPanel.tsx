import { PerfAuditPanel } from './PerfAuditPanel'
import { Alert, Collapse, Tag } from 'antd'
import type { PerfReview } from '../api/generationCandidates.contract'

export function PerfReviewPanel({review, final}: {review: PerfReview; final: boolean}) {
  const {interfaces, checks, prerequisites, variables, datasets, matchingEnvironments} = review
  const primary = final ? '直接请求' : '场景关联'
  const count = (status: string) => interfaces.filter(row => row.status === status).length
  const statuses = ['待补充', '间接覆盖', '无需压测', primary]
  return <section aria-label="性能生成评审" className="grid min-w-0 gap-2">
    {review.audit && <PerfAuditPanel audit={review.audit}/>}
    <div className="flex flex-wrap gap-2">
      <strong>{primary} {count(primary)} / {interfaces.length}</strong>
      {statuses.slice(0, 3).map(status => <Tag key={status}>{status} {count(status)}</Tag>)}
    </div>
    {final && <Alert showIcon type={checks.length || datasets.length || !matchingEnvironments ? 'warning' : 'info'}
      title="执行前核对" description={<div className="grid min-w-0 gap-1 break-words">
        <span>环境变量 {variables.join('、') || '无引用'} · 变量齐全的可用环境 {matchingEnvironments} 个</span>
        <span>导入时需绑定 {datasets.length} 组数据 · 仅检查配置，未验证凭据和服务可用性</span>
      </div>} />}
    <Collapse size="small" items={[
      {key:'coverage', label:'逐接口覆盖与取舍', children:statuses.flatMap(status => interfaces.filter(row => row.status === status).map(row =>
        <div key={row.id} className="grid gap-1 border-b border-app-surface-divider py-2">
          <div><Tag color={status === primary ? 'green' : status === '待补充' ? 'orange' : undefined}>{status}</Tag>{row.repository}</div>
          <code>{row.method} {row.path}</code>{row.reason && <span>{row.reason}</span>}
        </div>))},
      ...(prerequisites.length || datasets.length ? [{key:'prep', label:'数据绑定与前置条件', children:
        <ul className="list-disc pl-5">{[...datasets,...prerequisites].map(item => <li key={item}>{item}</li>)}</ul>}] : []),
    ]} />
  </section>
}
