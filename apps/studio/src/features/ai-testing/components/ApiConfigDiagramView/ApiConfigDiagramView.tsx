import { prefersReducedMotion } from '../../utils/prefersReducedMotion'
import { Empty } from 'antd'
import { useEffect, useMemo, useRef, useState } from 'react'
import { normalizeApiConfigCases } from '../../utils/apiConfigDiagram'
import { buildApiConfigContract } from '../../utils/apiConfigContract'
import { ApiConfigDetail } from './ApiConfigDetail'
import { ApiConfigInterfaceRail } from './ApiConfigInterfaceRail'
import { VIEW_GRID } from './apiConfigClasses'
import { useApiConfigDetail } from './useApiConfigDetail'

function ApiConfigState({ title, description }: { title: string; description: string }) {
  return <div className="flex min-h-[240px] flex-col items-center justify-center gap-3 p-6">
    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={<div className="flex flex-col gap-y-1">
      <strong className="text-[13px] text-[var(--ai-text)]">{title}</strong>
      <span className="text-[12px] text-[var(--ai-text-secondary)]">{description}</span>
    </div>} />
  </div>
}

export function ApiConfigDiagramView({ content }: { content: string }) {
  const data = useMemo(() => normalizeApiConfigCases(content), [content])
  const contracts = useMemo(() => new Map((data?.cases ?? []).map((apiCase) => [apiCase.key, buildApiConfigContract(apiCase)])), [data])
  const [selectedKey, setSelectedKey] = useState(() => data?.cases[0]?.key ?? '')
  const [query, setQuery] = useState('')
  const detailRef = useRef<HTMLDivElement>(null)
  const selectedCase = data?.cases.find((apiCase) => apiCase.key === selectedKey) ?? data?.cases[0]
  const selectedContract = selectedCase ? contracts.get(selectedCase.key) : undefined
  const detail = useApiConfigDetail(selectedCase, selectedContract)
  const normalizedQuery = query.trim().toLowerCase()
  const filteredCases = (data?.cases ?? []).filter((apiCase) => {
    return !normalizedQuery || `${apiCase.name} ${apiCase.method} ${apiCase.path}`.toLowerCase().includes(normalizedQuery)
  })

  useEffect(() => {
    setSelectedKey(data?.cases[0]?.key ?? '')
    setQuery('')
  }, [data])

  if (!data) {
    return <ApiConfigState title="当前接口配置无法解析" description="内容可能是正在编辑的中间态，或不是合法的接口配置 JSON / YAML。" />
  }
  if (!selectedCase || !selectedContract) {
    return <ApiConfigState title="暂无可视化的接口配置" description="当前产物还没有任何接口，请重新生成或切换到原文检查。" />
  }

  const selectInterface = (key: string) => {
    setSelectedKey(key)
    if (typeof window.matchMedia === 'function' && window.matchMedia('(max-width: 1200px)').matches) {
      detailRef.current?.scrollIntoView?.({ block: 'start', behavior: prefersReducedMotion() ? 'auto' : 'smooth' })
    }
  }

  return <div className="min-h-0 text-[var(--ai-text)]">
    <div className={VIEW_GRID}>
      <ApiConfigInterfaceRail data={data} contracts={contracts} filteredCases={filteredCases} selectedKey={selectedCase.key}
        query={query} onQueryChange={setQuery} onSelect={selectInterface} />
      <div ref={detailRef} className="min-w-0 scroll-mt-4">
        <ApiConfigDetail apiCase={selectedCase} contract={selectedContract} {...detail} />
      </div>
    </div>
  </div>
}
