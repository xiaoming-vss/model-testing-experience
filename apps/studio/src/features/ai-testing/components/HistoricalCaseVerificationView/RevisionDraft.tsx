import { Button, Input } from 'antd'
import type { DraftBody, CaseSnapshotView } from '../../utils/historicalCaseVerificationView'
import { SECTION, SECTION_HEAD, SECTION_TITLE } from '../TestScopeAnalysisView/testScopeClasses'

export type DraftChange = (body: DraftBody) => void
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

export function DraftFields({ original, value, change }: { original: CaseSnapshotView; value: DraftBody; change?: (value: DraftBody) => void }) {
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

export function RevisionDraft({ original, draft, onDraftChange }: {
  original: CaseSnapshotView; draft: DraftBody; onDraftChange?: DraftChange
}) {
  return <section className={SECTION} aria-label="历史用例修改草稿">
    <div className={SECTION_HEAD}><h3 className={SECTION_TITLE}>修改草稿</h3></div>
    <p className="mb-2 text-xs text-app-surface-text-muted">采用核验结果后，完整用例将依据草稿判断覆盖范围。正式用例仅在完整用例审核入库后更新。</p>
    <DraftFields original={original} value={draft} change={onDraftChange} />
  </section>
}
