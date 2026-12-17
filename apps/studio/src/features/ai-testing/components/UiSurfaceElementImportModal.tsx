import { Alert, Button, Checkbox, Modal, Spin } from 'antd'
import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { getErrorMessage } from '@/utils/format'
import { generationChainApi } from '../api/generationChain.api'
import { DockCompactGenerateButton, DockHintBar, type DockGenerateConfig } from './CandidateDockActions'
import { generationTooltipText } from './candidateMeta'
import type {
  UiSurfaceElementImportGroup,
  UiSurfaceElementImportResult,
  UiSurfaceImportSkipReason,
} from '../api/generationChain.api'

const STACK = 'flex flex-col gap-3'
const ROW_WRAP = 'flex flex-wrap items-center gap-2'
const MUTED = 'text-[11px] text-app-surface-text-muted'
const GROW = 'min-w-0 flex-1'
const GROUP_TITLE = 'flex flex-wrap items-center gap-x-2 gap-y-1'
const MONO = 'font-mono text-[10px]'
const ACTION_ROW = 'ml-auto flex gap-2'
const SUMMARY_GRID = 'grid grid-cols-4 gap-2 max-[720px]:grid-cols-2'
const SUMMARY_CARD = 'rounded-[7px] border border-app-surface-border bg-app-surface px-3 py-2'
const SUMMARY_VALUE = 'block text-[18px] font-semibold leading-tight text-app-surface-text'
const SUMMARY_LABEL = 'mt-0.5 block text-[11px] text-app-surface-text-muted'

const SKIP_REASON: Record<UiSurfaceImportSkipReason, string> = {
  ambiguous: '运行时命中多个，定位不唯一',
  missing: '运行时未命中',
  no_locator: '没有可用定位',
  parameterized: '定位含参数占位符，需补参数定义',
  locator_too_long: '定位值过长',
  unsupported_locator: '定位方式不支持',
  duplicate: '清单内重复定位',
  invalid_route: '页面路由不可导入',
}

type Props = {
  open: boolean
  requirementId: string
  currentToken?: string
  candidateId?: string
  onClose: () => void
}

function GroupRow({ group, checked, onToggle }: {
  group: UiSurfaceElementImportGroup
  checked: boolean
  onToggle: () => void
}) {
  const selectable = group.create > 0
  return <label className={`flex items-start gap-2.5 rounded-[8px] border px-3 py-2.5 ${checked ? 'border-app-accent-border bg-app-accent-surface' : 'border-app-surface-border bg-app-surface'} ${selectable ? 'cursor-pointer' : 'cursor-default'}`}>
    <Checkbox className="mt-0.5" checked={checked} disabled={!selectable} onChange={onToggle} aria-label={`导入 ${group.name}`} />
    <span className={GROW}>
      <span className={GROUP_TITLE}>
        <strong className="text-[12.5px] font-semibold text-app-surface-text">{group.name}</strong>
        <code className="rounded-[4px] bg-app-surface-hover px-1.5 py-0.5 font-mono text-[10.5px] text-app-surface-text-muted">{group.routeTemplate}</code>
        {group.status === 'existing' ? <span className="rounded-[4px] border border-app-surface-border px-1.5 py-0.5 text-[10px] text-app-surface-text-muted">复用分组</span> : null}
      </span>
      <span className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[11px] text-app-surface-text-muted">
        <span>可导入 <b className="text-app-surface-text">{group.create}</b></span>
        <span>已存在 {group.existing}</span>
        <span>跳过 {group.skipped}</span>
        {group.create ? <span>已验证 {group.verified} · 待验证 {group.pending}</span> : null}
      </span>
    </span>
  </label>
}

function SkipDetails({ result }: { result: UiSurfaceElementImportResult }) {
  if (!result.skippedItems.length) return null
  return <details className="rounded-[8px] border border-app-surface-border bg-app-surface px-3 py-2">
    <summary className="cursor-pointer text-[11.5px] font-medium text-app-surface-text">
      跳过 {result.skippedItems.length} 个元素
    </summary>
    <ul className="mt-2 flex list-none flex-col gap-1.5 p-0">
      {result.skippedItems.map(item => <li key={`${item.pageId}:${item.controlId}`} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-[11px] text-app-surface-text-muted">
        <span className="font-medium text-app-surface-text">{item.name || item.controlId}</span>
        <code className={MONO}>{item.routeTemplate || item.pageId}</code>
        <span>{SKIP_REASON[item.reason]}</span>
      </li>)}
    </ul>
  </details>
}

function Summary({ result }: { result: UiSurfaceElementImportResult }) {
  const { totals } = result
  return <div className={SUMMARY_GRID}>
    <div className={SUMMARY_CARD}><strong className={SUMMARY_VALUE}>{totals.create}</strong><span className={SUMMARY_LABEL}>本次可导入</span></div>
    <div className={SUMMARY_CARD}><strong className={SUMMARY_VALUE}>{totals.existing}</strong><span className={SUMMARY_LABEL}>元素库已存在</span></div>
    <div className={SUMMARY_CARD}><strong className={SUMMARY_VALUE}>{totals.skipped}</strong><span className={SUMMARY_LABEL}>跳过</span></div>
    <div className={SUMMARY_CARD}><strong className={SUMMARY_VALUE}>{totals.verified}<span className="text-[12px] font-normal text-app-surface-text-muted"> / {totals.pending}</span></strong><span className={SUMMARY_LABEL}>已验证 / 待验证</span></div>
  </div>
}

/** 阶段侧栏入口：弹窗状态跟随入口挂载，切换当前内容时随之卸载。 */
export function UiSurfaceElementImportDock({ requirementId, currentToken, candidateId, generate }: {
  requirementId: string
  currentToken?: string
  candidateId?: string
  generate?: DockGenerateConfig
}) {
  const [open, setOpen] = useState(false)
  const importHint = '写入冻结来源对应的软件仓库；先预演，已存在元素不覆盖。'
  return <>
    <section className="gc-candidate-dock" aria-label="导入元素库">
      <DockHintBar
        text={generate ? '生成先入候选 · 先预演不覆盖已有' : '先预演，已存在元素不覆盖'}
        tooltip={generate ? `${generationTooltipText(generate.trialAvailable)} ${importHint}` : importHint}
      />
      <div className="gc-candidate-primary-row">
        {generate ? <DockCompactGenerateButton generate={generate} /> : null}
        <Button className="gc-candidate-primary" type="primary" block={!generate} onClick={() => setOpen(true)}>导入元素库</Button>
      </div>
    </section>
    <UiSurfaceElementImportModal
      open={open}
      requirementId={requirementId}
      currentToken={currentToken}
      candidateId={candidateId}
      onClose={() => setOpen(false)}
    />
  </>
}

/** 已采用的 UI 元素盘点 → 当前软件仓库元素库：预演、按页面选择、确认导入。 */
export function UiSurfaceElementImportModal({ open, requirementId, currentToken, candidateId, onClose }: Props) {
  const client = useQueryClient()
  const request = useRef(0)
  const [preview, setPreview] = useState<UiSurfaceElementImportResult | null>(null)
  const [result, setResult] = useState<UiSurfaceElementImportResult | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')

  function loadPreview(token: string, sequence: number) {
    setLoading(true)
    setError('')
    setResult(null)
    setPreview(null)
    setSelected([])
    generationChainApi.uiSurfaceElementImport(requirementId, {
      expectedCurrentToken: token,
      dryRun: true,
    }).then(data => {
      if (sequence !== request.current) return
      setPreview(data)
      setSelected(data.groups.filter(group => group.create > 0).map(group => group.routeTemplate))
    }).catch(cause => {
      if (sequence !== request.current) return
      setError(getErrorMessage(cause))
    }).finally(() => {
      if (sequence === request.current) setLoading(false)
    })
  }

  useEffect(() => {
    if (!open || !currentToken) return
    const sequence = ++request.current
    loadPreview(currentToken, sequence)
    return () => { request.current += 1 }
    // Re-preview when the adopted content changes; other props are stable while open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, currentToken, requirementId])

  const selectable = (preview?.groups ?? []).filter(group => group.create > 0)
  const selectedCreate = (preview?.groups ?? [])
    .filter(group => selected.includes(group.routeTemplate))
    .reduce((total, group) => total + group.create, 0)
  const allSelected = selectable.length > 0 && selectedCreate === selectable.reduce((total, group) => total + group.create, 0)

  function toggle(route: string) {
    setSelected(current => current.includes(route) ? current.filter(item => item !== route) : [...current, route])
  }

  function toggleAll() {
    setSelected(allSelected ? [] : selectable.map(group => group.routeTemplate))
  }

  async function importSelected() {
    if (!preview || !currentToken || selectedCreate === 0) return
    setLoading(true)
    setError('')
    try {
      const data = await generationChainApi.uiSurfaceElementImport(requirementId, {
        expectedCurrentToken: currentToken,
        dryRun: false,
        routeTemplates: selected,
      })
      setResult(data)
      void client.invalidateQueries({ queryKey: ['uiElementLibrary'] })
    } catch (cause) {
      setError(getErrorMessage(cause))
    } finally {
      setLoading(false)
    }
  }

  const showing = result ?? preview
  const libraryHref = showing
    ? `/asset-library?tab=elements&softwareRepositoryId=${encodeURIComponent(showing.repository.softwareRepositoryId)}`
    : '/asset-library?tab=elements'

  return <Modal
    open={open}
    title="导入元素库"
    width="min(760px, calc(100vw - 32px))"
    centered
    destroyOnHidden
    onCancel={onClose}
    footer={result ? <div className={ROW_WRAP}>
      <span className={MUTED}>已写入 {result.repository.name} 的元素库</span>
      <span className={ACTION_ROW}>
        <Button onClick={onClose}>关闭</Button>
        <Button type="primary" href={libraryHref} onClick={onClose}>查看元素库</Button>
      </span>
    </div> : <div className={ROW_WRAP}>
      <span className={MUTED}>只写入当前采用内容，已存在的元素不会覆盖</span>
      <span className={ACTION_ROW}>
        <Button onClick={onClose}>取消</Button>
        <Button loading={loading} disabled={!currentToken} onClick={() => currentToken && loadPreview(currentToken, ++request.current)}>重新预演</Button>
        <Button type="primary" loading={loading} disabled={!preview || selectedCreate === 0} onClick={() => void importSelected()}>
          {selectedCreate ? `导入 ${selectedCreate} 个元素` : '导入元素'}
        </Button>
      </span>
    </div>}
    styles={{ body: { maxHeight: 'calc(100vh - 240px)', overflowY: 'auto' } }}
  >
    <div className={`${STACK} pt-1`}>
      <div className="flex flex-wrap items-center gap-2 text-[11px] text-app-surface-text-muted">
        <span className="inline-flex items-center rounded-[5px] border border-app-accent-border bg-app-accent-surface px-1.5 py-0.5 text-[10px] font-semibold text-app-accent">当前采用</span>
        <span>从 UI 元素盘点写入冻结来源对应的软件仓库</span>
        {candidateId ? <span className="ml-auto font-mono text-[10px]">{candidateId.slice(0, 8)}</span> : null}
      </div>

      {error ? <Alert showIcon type="error" title="导入未完成" description={error} /> : null}
      {loading && !preview ? <div className="flex justify-center py-12"><Spin /></div> : null}

      {result ? <>
        <Alert
          showIcon
          type={result.totals.create > 0 ? 'success' : 'info'}
          title={result.totals.create > 0 ? `已导入 ${result.totals.create} 个元素到「${result.repository.name}」` : '没有新增元素'}
          description={`已存在 ${result.totals.existing} 个；跳过 ${result.totals.skipped} 个。`}
        />
        <Summary result={result} />
        <SkipDetails result={result} />
        <div className="rounded-[8px] border border-app-surface-border bg-app-surface px-3 py-2.5 text-[11px] leading-[1.6] text-app-surface-text-muted">
          已验证元素来自运行时唯一命中；待验证元素来自源码推断或尚未核验，可在元素库继续确认。
        </div>
      </> : null}

      {!result && preview ? <>
        {preview.groups.length === 0 ? <Alert showIcon type="info" title="当前盘点没有可导入的元素" description="所有控件都因缺少定位、定位不唯一或需要参数定义而跳过。" /> : <>
          <Summary result={preview} />
          <div className={ROW_WRAP}>
            <Checkbox
              checked={allSelected}
              indeterminate={selectedCreate > 0 && !allSelected}
              disabled={!selectable.length}
              onChange={toggleAll}
            >全选可导入页面</Checkbox>
            <span className="ml-auto text-[11px] text-app-surface-text-muted">已选 {selectedCreate} 个元素</span>
          </div>
          <section className={STACK} aria-label="选择导入页面">
            {preview.groups.map(group => <GroupRow key={group.routeTemplate} group={group} checked={selected.includes(group.routeTemplate)} onToggle={() => toggle(group.routeTemplate)} />)}
          </section>
        </>}
        <SkipDetails result={preview} />
        <div className="rounded-[8px] border border-app-surface-border bg-app-surface px-3 py-2.5 text-[11px] leading-[1.6] text-app-surface-text-muted">
          页面路由写入元素库的页面分组；同名元素不覆盖。本次最多导入当前页面清单中的固定定位，参数模板留待元素库人工补充。
        </div>
      </> : null}

      {!result && !preview && !loading && !error ? <div className="rounded-[8px] border border-dashed border-app-surface-border px-3 py-4 text-[11px] text-app-surface-text-muted">
        读取当前采用的 UI 元素盘点…
      </div> : null}
    </div>
  </Modal>
}
