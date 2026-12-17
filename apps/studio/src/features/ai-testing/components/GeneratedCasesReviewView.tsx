import { CompressOutlined, FileTextOutlined, HistoryOutlined, MinusSquareOutlined, PictureOutlined, PlusSquareOutlined } from '@ant-design/icons'
import { Empty, Modal } from 'antd'
import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import { JsonEditor } from '@/shared/components/JsonEditor/JsonEditor'
import { notify } from '@/shared/utils/toast'
import { cx } from '@/shared/utils/cx'
import { isJsonText } from '../utils/functionalOutput'
import {
  buildGeneratedCasesModel,
  readGeneratedCaseHistory,
  type GeneratedCaseEntry,
  type GeneratedCasesModel,
} from '../utils/generatedCasesModel'
import type { GeneratedCasesSelection } from '../utils/generatedCasesGraph'
import type { FunctionReview } from '../api/generationCandidates.contract'
import type { ChangeKind, ReviewAction } from '../utils/functionChanges'
import { ChangeToolbar, HistoryChangeDetail } from './FunctionChangeReview'
import { GeneratedCaseHistory } from './GeneratedCaseHistory'
import { GeneratedCasesGraph, type GeneratedCasesGraphHandle } from './GeneratedCasesGraph'
import { GRAPH_TOOL_BUTTON_CLASS, GRAPH_TOOL_BUTTON_STRONG_CLASS } from './graphWorkbenchClasses'
import artifactStyles from '../styles/artifact-cases.module.css'

type Props = {
  review?: FunctionReview
  onReview?: ReviewAction
  imported?: boolean
  content: string
  onChange?: (content: string) => void
  /** 删除用例只在候选草稿工作台开启；版本阅读弹窗只读展示。 */
  allowDelete?: boolean
  rootTitle?: string
  selectedCaseKey?: string
  onCaseSelect?: (key: string, raw: Record<string, unknown>) => void
}

const INLINE_GAP = 'inline-flex items-center gap-1'
const FOCUS_LABEL = 'min-w-0 truncate'

function sceneIdsOf(model: GeneratedCasesModel) {
  return model.modules.flatMap(module => module.scenes.map(scene => scene.id))
}

function scenesOfModule(module: GeneratedCasesModel['modules'][number]) {
  return module.scenes.map(scene => scene.id)
}

function GeneratedCasesFallback({ content, history }: {
  content: string
  history: ReturnType<typeof readGeneratedCaseHistory>
}) {
  if (history) return <div className="min-h-0 flex-1 overflow-y-auto bg-app-surface p-4">
    <p className="mb-3 text-sm text-app-surface-text">本轮没有新生成的用例</p>
    <GeneratedCaseHistory findings={history} />
  </div>
  return <div className="flex min-h-0 flex-1 items-center justify-center bg-app-surface p-6">
    {isJsonText(content) ? <JsonEditor value={content} readOnly foldable minHeight={0} /> : <Empty description="用例格式无效，请重新生成" />}
  </div>
}

function reviewFocus(selection: GeneratedCasesSelection, model: GeneratedCasesModel, active?: GeneratedCaseEntry) {
  const module = selection.kind === 'module' ? model.modules.find(item => item.id === selection.id) : undefined
  const scene = selection.kind === 'scene' ? model.modules.flatMap(item => item.scenes).find(item => item.id === selection.id) : undefined
  const targets = module?.entries ?? scene?.cases ?? model.entries
  const scope = module?.title ?? scene?.title
  const focus = { label: active?.testCase.displayName ?? scope ?? '全部用例', meta: active ? '用例' : scene ? '用例类型' : '模块', count: targets.length }
  return { focus, targets, scope: scope ?? '筛选内' }
}

export function GeneratedCasesReviewView({
  content,
  onChange,
  allowDelete = false,
  rootTitle = '完整用例',
  selectedCaseKey,
  onCaseSelect, review, onReview, imported,
}: Props) {
  const [filter, setFilter] = useState<ChangeKind | 'all'>('all')
  const [detailOpen, setDetailOpen] = useState(false)
  const all = useMemo(() => buildGeneratedCasesModel(content, 'all', review, imported), [content, review, imported])
  const effective = all?.entries.some(entry => entry.changeType === filter) ? filter : 'all'
  const model = useMemo(() => effective === 'all' ? all : buildGeneratedCasesModel(content, effective, review, imported),
    [content, effective, review, imported, all])
  const history = useMemo(() => readGeneratedCaseHistory(content), [content])
  const [selection, setSelection] = useState<GeneratedCasesSelection>({ kind: 'overview' })
  const [expandedScenes, setExpandedScenes] = useState<Set<string>>(() => new Set())
  const [historyOpen, setHistoryOpen] = useState(false)
  const [savingImage, setSavingImage] = useState(false)
  const [focusTick, setFocusTick] = useState(0)
  const graphRef = useRef<GeneratedCasesGraphHandle | null>(null)
  const autoSelectedEdit = useRef(false)

  const allSceneIds = useMemo(() => (model ? sceneIdsOf(model) : []), [model])
  const allExpanded = allSceneIds.length > 0 && allSceneIds.every(id => expandedScenes.has(id))
  const activeEntry = selection.kind === 'case' && model ? model.entryByKey.get(selection.key) : undefined
  const canEdit = Boolean(onChange)
  const canDelete = Boolean(onChange && allowDelete)
  const historyEntries = history?.filter(item => !item.original) ?? []

  const selectEntry = useCallback((entry: GeneratedCaseEntry, modelForScene: GeneratedCasesModel | null = model, options: { focus?: boolean } = {}) => {
    if (!modelForScene) return
    const scene = modelForScene.sceneByEntryKey.get(entry.key)
    if (scene) setExpandedScenes(current => new Set(current).add(scene.id))
    setSelection({ kind: 'case', key: entry.key })
    onCaseSelect?.(entry.key, entry.testCase.raw)
    if (options.focus) setFocusTick(tick => tick + 1)
  }, [model, onCaseSelect])

  useEffect(() => {
    if (autoSelectedEdit.current || !onChange || selectedCaseKey || !model?.entries.length) return
    autoSelectedEdit.current = true
    selectEntry(model.entries[0], model)
    setFocusTick(tick => tick + 1)
  }, [model, onChange, selectEntry, selectedCaseKey])

  useEffect(() => {
    if (!selectedCaseKey || !model) return
    const entry = model.entryByKey.get(selectedCaseKey)
    if (!entry) return
    const scene = model.sceneByEntryKey.get(entry.key)
    if (scene) setExpandedScenes(current => new Set(current).add(scene.id))
    setSelection({ kind: 'case', key: entry.key })
    setFocusTick(tick => tick + 1)
  }, [model, selectedCaseKey])

  useEffect(() => {
    if (!model || selection.kind !== 'case' || model.entryByKey.has(selection.key)) return
    setSelection({ kind: 'overview' })
  }, [model, selection])

  const toggleScene = useCallback((sceneId: string) => {
    setExpandedScenes((current) => {
      const next = new Set(current)
      if (next.has(sceneId)) next.delete(sceneId)
      else next.add(sceneId)
      return next
    })
    setSelection({ kind: 'scene', id: sceneId })
  }, [])

  const toggleModule = useCallback((module: GeneratedCasesModel['modules'][number]) => {
    const ids = scenesOfModule(module)
    setExpandedScenes((current) => {
      const next = new Set(current)
      const allOn = ids.length > 0 && ids.every(id => next.has(id))
      ids.forEach((id) => {
        if (allOn) next.delete(id)
        else next.add(id)
      })
      return next
    })
    setSelection({ kind: 'module', id: module.id })
  }, [])

  const selectFromGraph = useCallback((next: GeneratedCasesSelection) => {
    if (next.kind === 'case' && model) {
      const entry = model.entryByKey.get(next.key)
      if (entry) {
        setDetailOpen(Boolean(entry.finding))
        const scene = model.sceneByEntryKey.get(entry.key)
        if (scene) setExpandedScenes(current => new Set(current).add(scene.id))
      }
    }
    setSelection(next)
  }, [model])

  const selectSceneFromGraph = useCallback((sceneId: string) => {
    toggleScene(sceneId)
  }, [toggleScene])

  const selectModuleFromGraph = useCallback((moduleId: string) => {
    const module = model?.modules.find(item => item.id === moduleId)
    if (module) toggleModule(module)
  }, [model, toggleModule])

  const resetSelection = () => {
    setSelection({ kind: 'overview' })
  }

  const toggleAll = () => {
    setExpandedScenes(allExpanded ? new Set() : new Set(allSceneIds))
    setSelection({ kind: 'overview' })
  }

  const updateCase = useCallback((entry: GeneratedCaseEntry, patch: Record<string, unknown>) => {
    if (!onChange || entry.finding) return
    const parsed: unknown = JSON.parse(content)
    const cases = Array.isArray(parsed) ? parsed : (parsed as { cases?: unknown[] } | null)?.cases
    if (!Array.isArray(cases) || !cases[entry.testCase.sourceIndex]) return
    const nextCases = cases.slice()
    nextCases[entry.testCase.sourceIndex] = { ...(nextCases[entry.testCase.sourceIndex] as Record<string, unknown>), ...patch }
    const next = Array.isArray(parsed) ? nextCases : { ...(parsed as Record<string, unknown>), cases: nextCases }
    onChange(JSON.stringify(next, null, 2))
  }, [content, onChange])

  const deleteCase = useCallback((entry: GeneratedCaseEntry) => {
    if (!onChange || !allowDelete || !model || entry.finding) return
    const parsed: unknown = JSON.parse(content)
    const cases = Array.isArray(parsed) ? parsed : (parsed as { cases?: unknown[] } | null)?.cases
    if (!Array.isArray(cases)) return
    const deletedIndex = entry.testCase.sourceIndex
    if (!cases[deletedIndex]) return
    const nextCases = cases.filter((_, index) => index !== deletedIndex)
    const next = Array.isArray(parsed) ? nextCases : { ...(parsed as Record<string, unknown>), cases: nextCases }
    const nextContent = JSON.stringify(next, null, 2)
    onChange(nextContent)

    const nextModel = buildGeneratedCasesModel(nextContent)
    if (!nextModel?.entries.length) {
      setSelection({ kind: 'overview' })
      return
    }
    const current = selection.kind === 'case' ? model.entryByKey.get(selection.key) : undefined
    let nextEntry: GeneratedCaseEntry | undefined
    if (current && current.key !== entry.key) {
      const targetIndex = current.testCase.sourceIndex > deletedIndex ? current.testCase.sourceIndex - 1 : current.testCase.sourceIndex
      nextEntry = nextModel.entries.find(item => item.testCase.sourceIndex === targetIndex
        && item.moduleName === current.moduleName
        && item.caseType === current.caseType)
    }
    if (!nextEntry) {
      const position = model.entries.findIndex(item => item.key === entry.key)
      nextEntry = nextModel.entries[Math.min(Math.max(position, 0), nextModel.entries.length - 1)]
    }
    if (nextEntry) selectEntry(nextEntry, nextModel)
    else setSelection({ kind: 'overview' })
  }, [allowDelete, content, model, onChange, selectEntry, selection])

  const saveImage = async () => {
    if (!graphRef.current) return
    setSavingImage(true)
    try {
      await graphRef.current.saveImage()
      notify.success('图谱已保存')
    } catch {
      notify.error('图片导出失败，请重试')
    } finally {
      setSavingImage(false)
    }
  }

  if (!model || !all) return <GeneratedCasesFallback content={content} history={history} />

  const { focus, targets, scope } = reviewFocus(selection, model, activeEntry)

  return <div className={cx('flex min-h-0 flex-1 flex-col overflow-hidden bg-app-surface', artifactStyles.scope)}>
    <ChangeToolbar content={content} entries={all.entries} review={review} onReview={onReview} active={activeEntry} filter={effective}
      targets={targets} scope={scope}
      select={value => { setFilter(value); resetSelection(); setExpandedScenes(new Set()) }} />
    {activeEntry?.finding && detailOpen && <HistoryChangeDetail entry={activeEntry} content={content} onChange={onChange}
      onReview={onReview} close={() => setDetailOpen(false)} />}
    <div className="relative flex min-h-0 flex-1 overflow-hidden">
      <main className="relative flex min-h-0 min-w-0 flex-1 flex-col" aria-label="完整用例图谱">
        <h1 className="sr-only">{rootTitle}图谱</h1>
        <GeneratedCasesGraph
          ref={graphRef}
          model={model}
          selection={selection}
          expandedSceneIds={expandedScenes}
          rootTitle={rootTitle}
          focusKey={activeEntry?.key}
          focusTick={focusTick}
          canEdit={canEdit}
          canDelete={canDelete}
          onChangeCase={canEdit ? updateCase : undefined}
          onDeleteCase={canDelete ? deleteCase : undefined}
          onSelect={selectFromGraph}
          onSceneSelect={selectSceneFromGraph}
          onModuleSelect={selectModuleFromGraph}
          onCloseDetail={() => setSelection({ kind: 'overview' })}
        />

        <div className="pointer-events-none absolute inset-x-0 top-0 z-10 flex flex-wrap items-start justify-between gap-2 p-3">
          <button type="button" className="pointer-events-auto inline-flex max-w-[min(520px,calc(100%-8px))] shrink-0 cursor-pointer items-center gap-1.5 rounded-[7px] border border-app-surface-border bg-app-surface px-2.5 py-1.5 text-[11px] text-app-surface-text hover:border-app-accent-border" title="回到总览" onClick={resetSelection}>
            <span className="shrink-0 font-semibold text-app-accent">{focus.meta}</span>
            <span className={FOCUS_LABEL}>{focus.label}</span>
            <span className="shrink-0 rounded-[3px] bg-app-surface-hover px-1 font-mono text-[9.5px] text-app-surface-text-muted">{focus.count}</span>
          </button>
          <div className="pointer-events-auto flex min-w-0 flex-wrap items-center justify-end gap-1.5">
            <span className="inline-flex h-7 flex-none items-center gap-1 rounded-[6px] border border-app-surface-border bg-app-surface px-2 text-[10.5px] text-app-surface-text-muted" title={canEdit ? '当前候选可直接在图内详情卡编辑' : '当前产物只读'}>
              <FileTextOutlined aria-hidden />{canEdit ? '草稿可编辑' : '只读产物'}
            </span>
            {historyEntries.length
              ? <button type="button" className={GRAPH_TOOL_BUTTON_CLASS} title="查看历史用例核验结论" onClick={() => setHistoryOpen(true)}>
                <HistoryOutlined aria-hidden />历史核验<span className="rounded-[3px] bg-app-surface-hover px-1 font-mono text-[9.5px]">{historyEntries.length}</span>
              </button>
              : null}
            <button type="button" className={GRAPH_TOOL_BUTTON_STRONG_CLASS} aria-pressed={allExpanded} onClick={toggleAll}>
              {allExpanded ? <MinusSquareOutlined aria-hidden /> : <PlusSquareOutlined aria-hidden />}
              {allExpanded ? '收起全部' : '全部展开'}
            </button>
            <button type="button" className={GRAPH_TOOL_BUTTON_CLASS} title="适应画布" aria-label="适应画布" onClick={() => graphRef.current?.fitView()}><CompressOutlined aria-hidden />适应画布</button>
            <ProjectActionButton action="write" size="small" icon={<PictureOutlined aria-hidden />} loading={savingImage} onClick={() => void saveImage()}>保存图谱</ProjectActionButton>
          </div>
        </div>

        <div className="pointer-events-none absolute bottom-3 left-3 z-10 flex items-center gap-3 rounded-[6px] border border-app-surface-border bg-app-surface px-2.5 py-1.5 text-[10px] text-app-surface-text-muted" aria-label="图例">
          <span className={INLINE_GAP}><i className="size-1.5 rounded-full bg-[var(--app-graph-edge-primary)]" aria-hidden />模块</span>
          <span className={INLINE_GAP}><i className="size-1.5 rounded-full bg-[var(--app-graph-edge-reference)]" aria-hidden />用例类型</span>
          <span className={INLINE_GAP}><i className="size-[7px] rounded-full border border-app-surface-border" aria-hidden />用例</span>
        </div>
        <span className="pointer-events-none absolute bottom-3 right-3 z-10 text-[10px] text-app-surface-text-muted">滚轮浏览 · Ctrl + 滚轮缩放</span>
      </main>
    </div>
    <Modal
      open={historyOpen}
      title={<span className="flex flex-col gap-0.5"><span className="text-[10px] font-normal tracking-[0.04em] text-app-surface-text-muted">上一轮核验</span><span className="text-[13px] font-semibold text-app-surface-text">历史用例结论</span></span>}
      footer={null}
      width={640}
      centered
      destroyOnHidden
      onCancel={() => setHistoryOpen(false)}
      styles={{ body: { maxHeight: '68vh', overflowY: 'auto' } }}
    >
      {history ? <GeneratedCaseHistory findings={history} showHeading={false} /> : null}
    </Modal>
  </div>
}
