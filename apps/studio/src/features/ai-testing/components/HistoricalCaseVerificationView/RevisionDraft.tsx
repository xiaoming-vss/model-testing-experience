import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Alert, Button, Input, Popconfirm } from 'antd'
import { getErrorMessage } from '@/utils/format'
import { historyDraftsApi, reviewKey, type DraftBody, type DraftReceipt, type DraftScope } from '../../api/historyDrafts.api'
import type { CaseFindingView, CaseSnapshotView } from '../../utils/historicalCaseVerificationView'
import { SECTION, SECTION_HEAD, SECTION_TITLE } from '../TestScopeAnalysisView/testScopeClasses'

export type DraftReview = {
  edit: DraftBody | null
  setEdit: (body: DraftBody | null) => void
  scope?: DraftScope
  receipt?: DraftReceipt
  loading: boolean
  failed: boolean
  reload: () => void
}
const cell = 'min-w-0 whitespace-pre-wrap px-3 py-2 leading-relaxed [overflow-wrap:anywhere]'
const pair = 'grid grid-cols-2 divide-x divide-app-surface-border max-narrow:grid-cols-1 max-narrow:divide-x-0'
const replaceAt = <T,>(items: T[], i: number, next: T) => items.map((item, index) => i === index ? next : item)

function Field({ label, before, after, edit, remove }: {
  label: string; before?: string; after?: string; edit?: (text: string) => void; remove?: () => void
}) {
  const changed = before !== after
  return <div className="border-t border-app-surface-border">
    <div className="flex items-center gap-2 bg-app-surface-hover px-3 py-1 text-xs text-app-surface-text-muted">
      {label}
      {changed ? <span className="font-medium text-app-accent">{before === undefined ? '新增' : after === undefined ? '删除' : '修改'}</span> : null}
      {remove ? <Button type="link" size="small" danger className="ml-auto" onClick={remove}>移除{label}</Button> : null}
    </div>
    <div className={pair}>
      <div className={cell}><span className="hidden text-app-surface-text-muted max-narrow:inline">原文 · </span>{before || '—'}</div>
      <div className={`${cell} ${changed ? 'bg-app-accent-surface' : ''}`}>
        <span className="hidden text-app-surface-text-muted max-narrow:inline">草稿 · </span>
        {edit && after !== undefined ? <Input.TextArea aria-label={label} autoSize={{ minRows: 1 }} value={after} onChange={event => edit(event.target.value)} /> : after || '—'}
      </div>
    </div>
  </div>
}

function DraftFields({ original, value, change }: { original: CaseSnapshotView; value: DraftBody; change?: (value: DraftBody) => void }) {
  const pre = value.preconditions
  const steps = value.steps
  return <div className="overflow-hidden rounded-lg border border-app-surface-border text-[13px] text-app-surface-text">
    <div className={`${pair} font-semibold max-narrow:hidden`}><div className={cell}>原用例 · 核验快照</div><div className={cell}>修改草稿</div></div>
    <Field label="用例名称" before={original.title} after={value.title} edit={change && (title => change({ ...value, title }))} />
    <Field label="模块" before={original.module} after={value.module} edit={change && (module => change({ ...value, module }))} />
    {Array.from({ length: Math.max(pre.length, original.preconditions.length) }, (_, i) =>
      <Field key={i} label={`前置条件 ${i + 1}`} before={original.preconditions[i]?.text} after={pre[i]}
        edit={change && (text => change({ ...value, preconditions: replaceAt(pre, i, text) }))}
        remove={change && i < pre.length ? () => change({ ...value, preconditions: pre.filter((_, n) => i !== n) }) : undefined} />)}
    {change ? <Button type="link" onClick={() => change({ ...value, preconditions: [...pre, ''] })}>添加前置条件</Button> : null}
    {Array.from({ length: Math.max(steps.length, original.steps.length) }, (_, i) =>
      <div key={i}>
        {(['action', 'expected'] as const).map(field =>
          <Field key={field} label={`步骤 ${i + 1} · ${field === 'action' ? '操作' : '预期'}`} before={original.steps[i]?.[field]} after={steps[i]?.[field]}
            edit={change && (text => change({ ...value, steps: replaceAt(steps, i, { ...steps[i], [field]: text }) }))} />)}
        {change && steps[i] && steps.length > 1 ? <Button type="link" danger size="small" onClick={() => change({ ...value, steps: steps.filter((_, n) => i !== n) })}>移除步骤 {i + 1}</Button> : null}
      </div>)}
    {change ? <Button type="link" onClick={() => change({ ...value, steps: [...steps, { action: '', expected: '' }] })}>添加步骤</Button> : null}
  </div>
}

export function RevisionDraft({ finding, original, draft, review }: {
  finding: CaseFindingView; original: CaseSnapshotView; draft: DraftBody; review: DraftReview
}) {
  const { scope, receipt, edit, setEdit } = review
  const client = useQueryClient()
  const mutation = useMutation({
    mutationFn: (action: DraftReceipt['action']) => {
      if (!scope?.currentToken || !scope.writable) throw new Error('请先采用核验结果')
      return historyDraftsApi.decide(scope, {
        action, caseId: finding.caseId, caseSnapshotId: finding.caseSnapshotId,
        ...(action === 'apply' && edit ? { edited: edit } : {}),
      })
    },
    onSuccess: result => {
      client.setQueryData<DraftReceipt[]>(reviewKey(scope), prev => [...(prev ?? []).filter(r => r.caseId !== result.caseId), result])
      setEdit(null)
      if (result.action === 'apply') void client.invalidateQueries({ queryKey: ['caseLibraryCases'] })
    },
  })
  const value = edit ?? draft
  const valid = value.title.trim() && value.title.length <= 255 && value.module.length <= 120 && (!original.module || value.module.trim())
    && value.preconditions.every(text => text.trim()) && value.steps.length && value.steps.every(step => step.action.trim() && step.expected.trim())
  const enabled = scope?.writable && scope.currentToken && !receipt && !review.loading && !review.failed
  const label = edit ? '编辑后采用' : '采用修改'
  return <section className={SECTION} aria-label="历史用例修改草稿">
    <div className={SECTION_HEAD}><h3 className={SECTION_TITLE}>修改草稿</h3>
      {enabled && <Button size="small" disabled={mutation.isPending} onClick={() => setEdit(edit ? null : draft)}>{edit ? '取消编辑' : '编辑草稿'}</Button>}
    </div>
    {receipt ? <Alert type="success" showIcon title={receipt.action === 'apply' ? '已更新正式用例' : '已保留原用例'} description="下方保留核验时的原文和生成草稿，正式版本请在用例库查看。" /> :
      review.failed ? <Alert type="error" title="处理记录读取失败" action={<Button onClick={review.reload}>重试</Button>} /> :
      !scope?.currentToken ? <Alert type="info" title="采用本次核验结果后，可逐条审核草稿。采用核验结果不会改动正式用例。" /> : null}
    <DraftFields original={original} value={receipt ? draft : value} change={edit && enabled && !mutation.isPending ? setEdit : undefined} />
    {!receipt && mutation.error ? <Alert type="error" showIcon title={getErrorMessage(mutation.error)} action={<Button onClick={review.reload}>刷新记录</Button>} /> : null}
    {enabled ? <div className="mt-3 flex flex-wrap items-center gap-2">
      <Popconfirm title="更新这条正式用例？" description="保留原编号、所属测试集和执行记录。" okText="确认更新" cancelText="取消" onConfirm={() => mutation.mutate('apply')}>
        <Button type="primary" loading={mutation.isPending} disabled={!valid}>{label}</Button>
      </Popconfirm>
      <Popconfirm title="保留原用例并结束本次草稿审核？" okText="确认保留" cancelText="取消" onConfirm={() => mutation.mutate('keep')}>
        <Button disabled={mutation.isPending}>保留原用例</Button>
      </Popconfirm>
      {!valid && <span className="text-xs text-app-surface-text-muted">请检查名称、模块长度，并填写完整的前置条件、操作和预期。</span>}
    </div> : null}
  </section>
}
