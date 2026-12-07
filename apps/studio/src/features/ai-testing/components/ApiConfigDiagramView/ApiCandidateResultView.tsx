import { ArrowLeftOutlined, CopyOutlined } from '@ant-design/icons'
import { Button, Empty } from 'antd'
import { useLayoutEffect, useMemo, useRef, useState } from 'react'
import '@/shared/styles/surface-tokens.css'
import type { ApiMatchOutputSources } from '../../api/apiInterfaceMatch.api'
import { apiCandidateCaseYaml, apiCaseScenario, groupApiCandidateCases, rebindApiCandidateCase } from '../../utils/apiCandidateReview'
import { buildApiConfigContract } from '../../utils/apiConfigContract'
import type { ApiConfigCaseView, ApiConfigDiagramData } from '../../utils/apiConfigDiagram'
import { ArtifactModeControls } from '../ArtifactViewTabs'
import { ApiCandidateRail } from './ApiCandidateRail'
import { ApiCandidateRefreshFocus } from './ApiCandidateRefreshFocus'
import { ApiConfigDetail, PathText } from './ApiConfigDetail'
import { DETAIL_TITLE, METHOD_BASE, ORDER_TEXT, methodTone } from './apiConfigClasses'
import { useApiConfigDetail } from './useApiConfigDetail'
import { useVerifiedApiCandidateSources } from './useVerifiedApiCandidateSources'

export function ApiCandidateResultView({ data, sources }: { data: ApiConfigDiagramData; sources?: ApiMatchOutputSources }) {
  const verifiedSources = useVerifiedApiCandidateSources(data.originalContent, sources)
  const groups = useMemo(() => groupApiCandidateCases(data.cases, verifiedSources), [data, verifiedSources])
  const [selection, setSelection] = useState<{ cases: ApiConfigCaseView[]; row: ApiConfigCaseView | null | undefined }>(
    () => ({ cases: data.cases, row: data.cases[0] }),
  )
  const [mode, setMode] = useState<'visual' | 'yaml'>('visual')
  const [reading, setReading] = useState(false)
  const panel = useRef<HTMLDivElement>(null)
  const list = useRef<HTMLElement>(null)
  const openOnMobile = useRef<HTMLSpanElement>(null)
  const title = useRef<HTMLHeadingElement>(null)
  const savedScroll = useRef(0)
  const pendingFocus = useRef<'detail' | 'list' | null>(null)
  const row = selection.cases === data.cases || selection.row === null ? selection.row
    : selection.row && rebindApiCandidateCase(selection.cases, data.cases, selection.row)
  const needsSelection = row === null
  const apiCase = needsSelection ? undefined : row ?? data.cases[0]
  const contract = useMemo(() => apiCase && buildApiConfigContract(apiCase), [apiCase])
  const detail = useApiConfigDetail(apiCase, contract, true)
  const yaml = mode === 'yaml' && apiCase ? apiCandidateCaseYaml(apiCase) : null
  const wholeYaml = mode === 'yaml' && yaml === null

  useLayoutEffect(() => {
    if (selection.cases !== data.cases) {
      setSelection({ cases: data.cases, row: needsSelection ? null : apiCase })
    }
    if (!apiCase && reading) setReading(false)
  }, [apiCase, data.cases, needsSelection, reading, selection])

  useLayoutEffect(() => {
    const body = panel.current?.querySelector('[data-api-review-body]')
    if (body) body.scrollTop = 0
  }, [apiCase, mode])

  useLayoutEffect(() => {
    const next = pendingFocus.current
    pendingFocus.current = null
    if (next === 'detail' && openOnMobile.current?.getClientRects().length) {
      title.current?.focus({ preventScroll: true })
    }
    if (next === 'list' && list.current) {
      list.current.scrollTop = savedScroll.current
      const selected = list.current.querySelector<HTMLElement>('[aria-current=true]')
      const focusTarget = selected && !selected.closest('[hidden]') ? selected : list.current.parentElement?.querySelector('input')
      focusTarget?.focus({ preventScroll: true })
    }
  }, [reading, selection])

  function selectCase(key: string) {
    const item = data.cases.find((row) => row.key === key)
    if (!item) return
    savedScroll.current = list.current?.scrollTop ?? 0
    pendingFocus.current = 'detail'
    setSelection({ cases: data.cases, row: item })
    setReading(true)
  }

  function returnToList() {
    pendingFocus.current = 'list'
    setReading(false)
  }

  const header = apiCase ? <header className="shrink-0 border-b border-[var(--app-list-row-border)] px-4 py-3">
    <div className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3 gap-y-2">
      <span ref={openOnMobile} className="hidden @max-[48rem]:inline-flex">
        <Button size="small" icon={<ArrowLeftOutlined aria-hidden />} onClick={returnToList}>返回用例列表</Button>
      </span>
      <div className="flex min-w-0 flex-wrap items-baseline gap-x-2 gap-y-1 @max-[48rem]:col-span-2 @max-[48rem]:row-start-2">
        <h2 ref={title} tabIndex={-1} className={DETAIL_TITLE}>{apiCase.name}</h2>
        {apiCase.orderNo ? <span className={ORDER_TEXT}>#{apiCase.orderNo}</span> : null}
        <span className="text-[12px] font-medium text-[var(--ai-text-secondary)]">{apiCaseScenario(apiCase.name)}</span>
      </div>
      <div className="justify-self-end @max-[48rem]:col-start-2 @max-[48rem]:row-start-1">
        <ArtifactModeControls ariaLabel="用例详情视图" value={mode} onChange={(value) => setMode(value === 'yaml' ? 'yaml' : 'visual')}
          copyText={yaml ?? undefined} copyLabel="复制 YAML"
          onKeyDown={(event) => {
            if (event.target !== event.currentTarget || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(event.key)) return
            event.preventDefault()
            setMode((current) => current === 'yaml' ? 'visual' : 'yaml')
          }}
          options={[{ label: '可视化', value: 'visual' }, { label: 'YAML', value: 'yaml' }]} />
      </div>
    </div>
    <div className="mt-2 flex flex-wrap items-center gap-2">
      <span className={`${METHOD_BASE} ${methodTone(apiCase.method)}`}>{apiCase.method}</span>
      <code className="min-w-0 font-mono text-[12px] text-[var(--ai-text)] [overflow-wrap:anywhere]"><PathText path={apiCase.path} /></code>
      {apiCase.path !== '-' ? <Button size="small" icon={<CopyOutlined aria-hidden />} onClick={detail.onCopyPath}>复制路径</Button> : null}
    </div>
  </header> : null

  return <ApiCandidateRefreshFocus cases={data.cases} groups={groups} hasDetail={Boolean(apiCase)} listRef={list} panelRef={panel}>
    <section className="tp-surface @container flex min-h-0 min-w-0 flex-1 flex-col text-[var(--ai-text)]" aria-label="API 候选用例审阅">
      <div className="grid min-h-0 flex-1 grid-cols-[var(--app-sidebar-width)_minmax(0,1fr)] grid-rows-[minmax(0,1fr)] overflow-hidden rounded-[var(--srf-radius-card)] border border-[var(--app-surface-border)] @max-[48rem]:grid-cols-1">
        <ApiCandidateRail data={data} groups={groups} selected={apiCase} needsSelection={needsSelection}
          reading={reading && Boolean(apiCase)} listRef={list} onSelect={selectCase} />
        <div ref={panel} className={`min-h-0 min-w-0 flex-col bg-[var(--app-surface)] ${reading && apiCase ? 'flex' : 'flex @max-[48rem]:hidden'}`}
          onKeyDown={(event) => {
            if (event.key !== 'Escape' || !openOnMobile.current?.getClientRects().length) return
            event.stopPropagation()
            returnToList()
          }}>
          {apiCase && contract ? <ApiConfigDetail apiCase={apiCase} contract={contract}
            review={{ header, yaml: wholeYaml ? data.originalContent ?? '' : yaml, wholeYaml }} {...detail} />
            : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无用例详情" />}
        </div>
      </div>
    </section>
  </ApiCandidateRefreshFocus>
}
