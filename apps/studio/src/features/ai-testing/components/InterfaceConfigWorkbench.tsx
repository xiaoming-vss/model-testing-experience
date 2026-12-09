import { DeleteOutlined, MenuFoldOutlined, PlusOutlined, SearchOutlined } from '@ant-design/icons'
import { Button, Drawer, Input, Popconfirm, Select } from 'antd'
import { useEffect, useId, useState } from 'react'
import type { DependencyScenario, DependencyValidation } from '../api/apiDependency.contract'
import type { InterfaceConfigItem } from '../api/interfaceConfig.api'
import { groupedRelations } from '../utils/dependencyGraph'
import { InterfaceConfigSelectionRows } from './InterfaceConfigSelection'
import { matchHeadingClass } from './apiMatchLayout'
import styles from '../styles/interface-config-workspace.module.css'

type PoolProps = {
  items: InterfaceConfigItem[]
  scene?: DependencyScenario
  globallyUnassigned: number
  canRemove: boolean
  onRemove: (id: string) => void
  onJoin?: (id: string) => void
  onLibrary?: () => void
  restoredId?: string
  highlight?: { interfaceId: string }
}

function InterfacePool({ items, scene, globallyUnassigned, canRemove, onRemove, onJoin, onLibrary, restoredId, highlight }: PoolProps) {
  const sourceId = useId()
  const [all, setAll] = useState(false)
  const [query, setQuery] = useState('')
  const [source, setSource] = useState('all')
  const referenced = new Set(scene?.steps.map(step => step.interfaceId))
  const unplaced = items.filter(item => !referenced.has(item.interfaceId))
  const releaseFilters = () => { setQuery(''); setSource('all') }
  useEffect(() => {
    if (!restoredId && !highlight) return
    setAll(true)
    setQuery('')
    setSource('all')
  }, [restoredId, highlight])
  const needle = query.trim().toLocaleLowerCase()
  const visible = (all ? items : unplaced).filter(item => (source === 'all' || item.source === source) &&
    [item.name, item.path, item.fullPath, item.method, item.softwareRepositoryName, item.interfaceId].some(value => value?.toLocaleLowerCase().includes(needle)))
  return <section aria-label="接口资源池" className="flex min-h-0 min-w-0 flex-1 flex-col border-t border-(--srf-card-border)">
    <div className="space-y-2 p-3">
      <div className="flex flex-wrap items-center justify-between gap-1">
        <h3 className={`${matchHeadingClass} text-sm leading-6`}>接口资源池</h3>
        {onLibrary && <Button type="text" size="small" icon={<PlusOutlined aria-hidden />} onClick={onLibrary}>从接口库添加</Button>}
      </div>
      <p className="m-0 text-xs leading-5 text-(--srf-text-secondary)">全局未编入 <b>{globallyUnassigned}</b> · 未被任何场景引用</p>
      <div className="flex flex-wrap gap-1.5" role="group" aria-label="接口池范围">
        <Button size="small" type={all ? 'default' : 'primary'} aria-pressed={!all} onClick={() => setAll(false)}>当前未编入 {unplaced.length}</Button>
        <Button size="small" type={all ? 'primary' : 'default'} aria-pressed={all} onClick={() => setAll(true)}>全部选集 {items.length}</Button>
      </div>
      <div className="flex gap-1">
        <Input type="search" size="small" prefix={<SearchOutlined aria-hidden />} aria-label="搜索接口" allowClear
          className={styles.poolSearch} placeholder="名称或路径" value={query} onChange={event => setQuery(event.target.value)} />
        <Select id={sourceId} size="small" aria-label="接口来源" value={source} onChange={setSource} options={[
          { value: 'all', label: '全部来源' }, { value: 'automatic', label: '自动匹配' }, { value: 'manual', label: '手动添加' },
        ]} />
      </div>
    </div>
    <div className="min-h-0 overflow-auto px-3 pb-2">
      {visible.length ? <InterfaceConfigSelectionRows items={visible} compact canRemove={canRemove} onRemove={onRemove}
        highlightId={highlight?.interfaceId} restoredId={restoredId} onJoin={onJoin} referenced={referenced} />
        : <p className="m-0 py-3 text-xs leading-5 text-(--srf-text-secondary)">{needle || source !== 'all' ? '没有符合筛选条件的接口' : '此范围暂无接口'}
          {(needle || source !== 'all') && <Button type="link" size="small" onClick={releaseFilters}>清空筛选</Button>}</p>}
    </div>
  </section>
}

function SceneList({ scenarios, scene, validation, dirty, conflict, onSelect, onNew, onRemove, onCollapse }: {
  scenarios: DependencyScenario[]
  scene?: DependencyScenario
  validation?: DependencyValidation | null
  dirty: boolean
  conflict: boolean
  onSelect: (id: string) => void
  onNew?: () => void
  onRemove?: () => void
  onCollapse?: () => void
}) {
  const titleId = useId()
  return <section aria-labelledby={titleId} className={`${styles.sceneList} min-w-0 overflow-auto p-3`}>
    <div className="mb-2 flex flex-wrap items-center justify-between gap-1">
      <h3 id={titleId} className={`${matchHeadingClass} text-sm leading-6`}>
        场景 <span className="ms-0.5 text-xs tabular-nums text-(--srf-text-secondary)">{scenarios.length}</span>
      </h3>
      <div className="flex shrink-0 items-center gap-1">
        {onNew && <Button size="small" icon={<PlusOutlined aria-hidden />} onClick={onNew}>添加场景</Button>}
        {onCollapse && <Button type="text" size="small" aria-label="收起工作台" title="收起工作台" icon={<MenuFoldOutlined />} onClick={onCollapse} />}
      </div>
    </div>
    <ul className="m-0 list-none space-y-1 p-0">
      {scenarios.map(item => {
        const active = item === scene
        const ready = validation?.scenarios.find(result => result.scenarioId === item.scenarioId)?.status === 'ready'
        const status = !item.steps.length ? '空场景' : dirty ? '待保存校验' : ready ? '就绪' : '待核验'
        const tone = !item.steps.length ? 'empty' : !dirty && ready ? 'ready' : 'pending'
        return <li key={item.scenarioId} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-1">
          <button type="button" disabled={conflict} aria-current={active ? 'true' : undefined} onClick={() => onSelect(item.scenarioId)}
            className={`${styles.scene} min-w-0 flex-1 cursor-pointer rounded-lg border px-2 py-1.5 text-left`}>
            <strong className="block text-xs font-semibold [overflow-wrap:anywhere]">{item.title}</strong>
            <span className="mt-1 flex flex-wrap items-center gap-x-2 text-xs leading-5 text-(--srf-text-secondary)">
              <span>{item.steps.length} 步骤</span><span>{groupedRelations(item.dependencies).size} 连线</span>
              <span className={styles.sceneStatus} data-tone={tone}>{status}</span>
            </span>
          </button>
          {active && onRemove && <Popconfirm title="移除当前场景及其关系？" onConfirm={onRemove}>
            <Button type="text" danger size="small" title="移除场景" aria-label="移除场景" icon={<DeleteOutlined />} />
          </Popconfirm>}
        </li>
      })}
    </ul>
  </section>
}

export function InterfaceConfigWorkbench({ narrow, open, onClose, scenes, pool }: {
  narrow: boolean
  open: boolean
  onClose: () => void
  scenes: Omit<Parameters<typeof SceneList>[0], 'onCollapse'>
  pool: PoolProps
}) {
  const contents = <><SceneList {...scenes} onCollapse={narrow ? undefined : onClose} /><InterfacePool {...pool} /></>
  if (narrow) return <Drawer open={open} placement="left" size="min(22rem, 100vw)" title="场景与接口工作台" onClose={onClose}
    className={`tp-surface ${styles.rail} ${styles.surface}`}
    styles={{ body: { display: 'flex', flexDirection: 'column', padding: 0 } }}>{contents}</Drawer>
  return <aside aria-label="场景与接口工作台" hidden={!open}
    className={open ? `${styles.rail} flex w-[min(264px,34%)] shrink-0 flex-col overflow-hidden border-r border-(--srf-card-border)` : undefined}>
    {contents}
  </aside>
}
