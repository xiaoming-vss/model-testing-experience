import { canImportRecording } from '../utils/uiRecorded'
import { Alert, Button, Tag } from 'antd'
import { useState } from 'react'
import type { UiRecordedCaseItem, UiRecordedCasesArtifact } from '../api/uiRecorded.contract'

const statuses = { verified: '已验证', partial: '部分覆盖', blocked: '已阻塞', suspected_defect: '疑似缺陷' }
const coverage = { full: '完全覆盖', partial: '部分覆盖', excluded: '排除' }
const categories = {
  auth: '登录认证', permission: '权限不足', captcha: '验证码', test_data: '测试数据', environment: '环境异常',
  locator_ambiguous: '定位不唯一', write_mode_required: '需要写权限', high_risk_action: '高危操作',
  replay_unavailable: '回放不可用', repair_exhausted: '修复次数已用尽',
}
const results: Record<string, string> = {
  success: '成功', failed: '失败', error: '出错', canceled: '已取消', pending: '等待中', running: '运行中', skipped: '已跳过',
}

export function UiRecordedReviewView({ artifact, onRetry, onShowRaw }: {
  artifact: UiRecordedCasesArtifact
  onRetry?: (ids: string[]) => void
  onShowRaw: () => void
}) {
  const [id, setId] = useState('')
  const { cases, sourceRepository } = artifact
  const selected = cases.find(item => item.functionCaseId === id) ?? cases[0]
  const failed = cases.filter(item => !canImportRecording(item))
  const mismatches = cases.filter(item => item.status === 'suspected_defect' && canImportRecording(item)).length
  return <section aria-label="录制结果" className="flex min-h-0 flex-1 flex-col gap-3 overflow-auto">
    <div className="flex flex-wrap items-center gap-2 border-b border-[var(--app-surface-divider)] pb-3">
      {Object.entries(statuses).map(([status, label]) => <Tag key={status}>{label} {cases.filter(item => item.status === status).length}</Tag>)}
      <Button className="ml-auto" onClick={onShowRaw}>查看 YAML</Button>
      {onRetry && failed.length > 0 && <Button onClick={() => onRetry(failed.map(item => item.functionCaseId))}>重试失败用例（{failed.length}）</Button>}
    </div>
    <div className="flex flex-wrap gap-3 text-xs text-[var(--app-surface-text-muted)]">
      <span title={artifact.baseUrl}>{artifact.environmentName}</span>
      <span>{artifact.writeMode === 'read_only' ? '只读安全模式' : '允许测试环境写操作'}</span>
      <span title={sourceRepository?.commit}>{sourceRepository ? sourceRepository.pathWithNamespace + (sourceRepository.sourceConsulted ? ' · 已参考源码' : ' · 未参考源码') : '纯浏览器 · 未参考源码'}</span>
      <span>{cases.length - failed.length} 条用例可在采用后导入
        {mismatches > 0 && `（含 ${mismatches} 条当前环境断言未通过，已保留预期断言，以正式执行为准）`}
      </span>
    </div>
    <div className="grid min-h-0 flex-1 grid-cols-[minmax(12rem,30%)_1fr] gap-4 max-md:flex max-md:flex-col">
      <nav aria-label="录制用例" className="overflow-auto max-md:max-h-40 max-md:shrink-0">
        {cases.map(item => <button key={item.functionCaseId} type="button" aria-pressed={selected === item}
          className="flex w-full cursor-pointer items-start gap-1 border-0 border-b border-solid border-[var(--app-surface-divider)] bg-transparent px-2 py-3 text-left text-[var(--app-surface-text)] hover:bg-[var(--app-surface-hover)] aria-pressed:bg-[var(--app-surface-hover)] aria-pressed:font-semibold"
          onClick={() => setId(item.functionCaseId)}>
          <Tag>{statuses[item.status]}</Tag><span className="min-w-0 break-all">{item.functionCaseTitle}</span>
        </button>)}
      </nav>
      {selected && <CaseDetail key={selected.functionCaseId} item={selected} onRetry={onRetry} />}
    </div>
  </section>
}

function CaseDetail({ item, onRetry }: { item: UiRecordedCaseItem; onRetry?: (ids: string[]) => void }) {
  const { replay, blockingCategory } = item
  const steps = new Map(item.stepsJson.map(step => [step.orderNo, step]))
  return <article className="min-w-0 overflow-auto [overflow-wrap:anywhere] max-md:overflow-visible">
    <div className="mb-3 flex flex-wrap items-center gap-2">
      <strong>{[item.module, item.name || item.functionCaseTitle].filter(Boolean).join(' / ')}</strong>
      <Tag>{coverage[item.coverage]}</Tag>
      {onRetry && <Button size="small" onClick={() => onRetry([item.functionCaseId])}>重试此用例</Button>}
    </div>
    {item.status === 'suspected_defect' && canImportRecording(item) && <Alert type="info" showIcon
      title="所有步骤和定位器均已录制，可导入"
      description="当前环境的结果与预期不符。已保留预期断言，断言是否通过以正式执行结果为准。" />}
    {item.limitations.map((text, i) => <p key={i}>覆盖限制 · {text}</p>)}
    {(blockingCategory || item.blockingReason) && <Alert type="warning" showIcon className="mt-3"
      title={blockingCategory ? categories[blockingCategory] : statuses[item.status]} description={item.blockingReason} />}
    <h4 className="my-3">功能步骤与 UI 步骤</h4>
    {!item.stepMapping.length && <p>暂无步骤映射</p>}
    {item.stepMapping.map(mapping => <div key={mapping.sourceStepNo}
      className="grid grid-cols-2 gap-3 border-b border-[var(--app-surface-divider)] py-3 max-md:grid-cols-1">
      <div>{mapping.sourceStepNo}. {mapping.sourceAction}<div>预期 · {mapping.sourceExpected}</div></div>
      <div>{!mapping.mappedStepOrders.length && '未映射'}
        {mapping.mappedStepOrders.map(order => {
          const step = steps.get(order)
          return <div key={order}>#{order} {[step?.stepName, step?.keyword, step?.expectValue].filter(Boolean).join(' · ')}</div>
        })}
        {mapping.expectationCoverage.map((entry, i) => <div key={i}>
          {entry.status === 'covered' ? '已覆盖' : '未覆盖'}{entry.stepOrder && ' #' + entry.stepOrder} · {entry.quote} {entry.reason}
        </div>)}
      </div>
    </div>)}
    <h4 className="my-3">独立回放 · {replay ? results[replay.status] ?? replay.status : '未执行'}</h4>
    {replay && <>
      <div>{replay.durationMs != null && replay.durationMs + ' ms · '}修复 {item.repairRounds} 轮 · {replay.tracePath ? '有 Trace' : '无 Trace'} · {replay.stepResults.some(step => step.screenshotPath) ? '有截图' : '无截图'}</div>
      {replay.errorMessage && <Alert type="error" title={replay.failedStepOrder ? '步骤 #' + replay.failedStepOrder + ' 失败' : '回放失败'} description={replay.errorMessage} />}
      {replay.stepResults.map((step, i) => <div key={i} className="border-b border-[var(--app-surface-divider)] py-2">
        #{step.orderNo ?? i + 1} {step.stepName || step.keyword} · {step.status ? results[step.status] ?? step.status : step.success ? '成功' : '失败'}
        {step.durationMs != null && ' · ' + step.durationMs + ' ms'} {step.screenshotPath && ' · 截图'} {step.errorMessage}
      </div>)}
    </>}
  </article>
}
