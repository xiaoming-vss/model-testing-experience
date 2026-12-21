import { Button, Modal, Tag } from 'antd'
import { useMemo, useState } from 'react'
import { parseJsonRecord, toRecord, toRecordArray } from '@/shared/utils/value'
import { toDisplayText } from '../utils/functionalOutput'

import { evidenceLabels, type Evidence } from '../utils/functionalDraft'
import type { FunctionReview } from '../api/generationCandidates.contract'

function auditRows(content: string, review?: FunctionReview) {
  const doc = parseJsonRecord(content)
  const current = toRecordArray(doc?.historicalCaseFindings)
  const names = new Map([
    ...current.map(row => [row.caseId, row.title] as const),
    ...toRecordArray(doc?.cases).map(row => [row.case_id, row.case_title] as const),
  ])
  const disputed = toRecordArray(doc?.pendingTestPoints).map(row => ({
    title: [row.pointId, row.title].map(toDisplayText).join(' · '), type: '测试点待确认', pending: true,
    detail: toDisplayText(row.reason),
    context: [row.origin === 'review' ? '独立审查' : '正文生成', '未计入覆盖',
      ...(Array.isArray(row.assertionIds) ? row.assertionIds.map(toDisplayText) : [])].join(' · '),
  }))
  const pending = toRecordArray(doc?.pendingConfirmations).map(row => ({
    title: '以下内容暂不作为验收依据', type: '需求待确认', pending: true,
    detail: Array.isArray(row.items) ? row.items.map(toDisplayText).join('\n') : '',
    context: '材料 ' + toDisplayText(row.blockId) + ' · 仍需验收已确认的行为',
  }))
  const groups = toRecordArray(doc?.jointChecks).map(group => {
    const members = toRecordArray(group.members)
    const rejected = (id: unknown) => review?.['history:' + toDisplayText(id)] === 'reject'
    const incomplete = members.some(row => rejected(row.caseId))
    const lines = members.map(row => {
      const name = toDisplayText(names.get(row.caseId) ?? row.caseId)
      const steps = Array.isArray(row.steps) ? row.steps.join('、') : ''
      return (rejected(row.caseId) ? '已拒绝 · ' : '') + name + '（步骤 ' + steps + '）\n' + toDisplayText(row.branch)
    })
    return {
      title: group.target, pending: incomplete, type: incomplete ? '联合覆盖待补测' : '联合覆盖',
      detail: lines.join('\n'), context: toDisplayText(group.execution),
    }
  })
  const holds = current.filter(row => row.decision === 'needs_confirmation').map(row => ({
    title: row.title, detail: toRecord(row.retentionReview)?.reason, type: '失效待确认', pending: true,
    context: '保留原用例，不参与本次失效入库 · ' + toDisplayText(row.caseId),
  }))
  const checks = toRecordArray(doc?.coverageChecks).map(row => ({
    title: row.target, detail: row.resolution, pending: row.status === 'needs_review',
    type: row.status === 'matched' ? '已有覆盖' : row.status === 'added' ? '已补充' : '缺口待核实',
    context: [row.blockId, row.pointId, names.get(row.caseId)].map(toDisplayText).filter(Boolean).join(' · '),
  }))
  const assertions = (toRecordArray(doc?.assertionEvidence) as Evidence[]).map(row => {
    const links = toRecordArray(row.evidence)
    const notes = [...new Set(links.map(link => toDisplayText(link.reviewReason)).filter(Boolean))]
    return {
      title: [row.assertionId, row.check].join(' · '), type: evidenceLabels[row.status],
      pending: row.status === 'needs_review' || row.status === 'pending',
      detail: [row.pointId, names.get(row.historicalCaseId) ?? row.historicalCaseId, row.exclusionReason, row.reviewReason, ...notes].map(toDisplayText).filter(Boolean).join('\n'),
      context: [...new Set(links.map(link =>
        toDisplayText(names.get(link.caseId) ?? link.caseId) + ' · 步骤 ' + toDisplayText(link.step)))].join('、'),
    }
  })
  const warnings = toRecordArray(doc?.reviewIssues).map(row => ({
    title: row.issue, detail: row.suggestion, pending: true,
    type: row.kind === 'duplicate_candidate' ? '疑似重复' : '需复核',
    context: Array.isArray(row.caseIds) ? row.caseIds.map(id => toDisplayText(names.get(id) ?? id)).join(' · ') : '',
  }))
  const shared = toRecordArray(doc?.sharedChecks).map(row => ({
    title: row.common, detail: row.keep, type: '可共用检查', pending: false,
    context: Array.isArray(row.caseIds) ? row.caseIds.map(id => toDisplayText(names.get(id) ?? id)).join(' · ') : '',
  }))
  return [...disputed, ...groups, ...pending, ...assertions, ...holds, ...checks, ...warnings, ...shared]
}

export function CoverageAudit({ content, review }: { content: string; review?: FunctionReview }) {
  const [open, setOpen] = useState(false)
  const rows = useMemo(() => auditRows(content, review), [content, review])
  if (!rows.length) return null
  const pending = rows.filter(row => row.pending).length
  return <>
    <Button size="small" onClick={() => setOpen(true)}>覆盖复核 {rows.length}{pending ? ' · 待核实 ' + pending : ''}</Button>
    <Modal title="覆盖复核" open={open} onCancel={() => setOpen(false)} centered footer={null}
      width="min(760px, calc(100vw - 32px))" styles={{ body: { maxHeight: '68vh', overflowY: 'auto' } }}>
      {rows.map((row, i) => <article key={i} className="space-y-1 border-b border-app-surface-border py-3 text-sm text-app-surface-text [overflow-wrap:anywhere]">
        <h3 className="font-semibold"><Tag color={row.pending ? 'orange' : 'green'}>{row.type}</Tag>{toDisplayText(row.title)}</h3>
        <p className="whitespace-pre-line">{toDisplayText(row.detail)}</p>
        <p className="text-xs text-app-surface-text-muted">{row.context}</p>
      </article>)}
    </Modal>
  </>
}
