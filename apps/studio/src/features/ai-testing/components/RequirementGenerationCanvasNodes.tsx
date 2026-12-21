import { ApartmentOutlined, AppstoreOutlined, BranchesOutlined, FileTextOutlined, LoadingOutlined, ProfileOutlined, UnorderedListOutlined } from '@ant-design/icons'
import { Handle, Position, type Node, type NodeProps } from '@xyflow/react'
import type { GenerationChainKind, GenerationChainStage } from '../api/generationChain.api'
import { generationStageClass, generationStageLabel, preparationLabel } from '../utils/generationStageDisplay'
import { historyInputHandle } from '../utils/generationCanvasLayout'
import type { RepositoryProfileHubTab } from './RepositoryProfileHubWorkspace'

export type GroupAction = (origin?: HTMLButtonElement) => void
export type GroupData = {
  kind: GenerationChainKind
  label: string
  status: string
  active?: boolean
  unconfigured?: boolean
  readOnlyUnconfigured?: boolean
  matchChipLabel?: string
  matchRunning?: boolean
  onConfigure?: GroupAction
  onSelect?: GroupAction
}
export type CardActions = { onOpen: (origin?: HTMLElement) => void }
export type StageData = { stage: GenerationChainStage; active: boolean; displayOrder?: number } & CardActions
export type SpecialData = { kind: 'content' | 'codeRisk'; active: boolean } & CardActions
export type ProfileCardSummary = {
  statusLabel: string
  statusClass: string
  running: boolean
  versionLabel?: string
  meta: string
  roleSummary?: string
  matchSummary?: string
  matchRunning?: boolean
}
export type ProfileCardData = ProfileCardSummary & { index: string }
export type ProfileData = ProfileCardData & {
  active: boolean
  onOpenTab?: (tab: RepositoryProfileHubTab, origin?: HTMLElement) => void
} & CardActions
export type RelationsData = { index: string; active: boolean } & CardActions
export type GroupNode = Node<GroupData, 'chainGroup'>
export type StageNode = Node<StageData, 'stage'>
export type SpecialNode = Node<SpecialData, 'special'>
export type ProfileNode = Node<ProfileData, 'profile'>
export type RelationsNode = Node<RelationsData, 'relations'>
export type CanvasNode = GroupNode | StageNode | SpecialNode | ProfileNode | RelationsNode

const ports = (
  <>
    <Handle type="target" position={Position.Left} className="gc-flow-handle" />
    <Handle type="target" position={Position.Top} id="top" className="gc-flow-handle" style={{ top: 0 }} />
    {/* 默认无 sourceHandle 的连线会取 DOM 中第一个 source 句柄，因此右侧主出口必须排在首位。 */}
    <Handle type="source" position={Position.Right} className="gc-flow-handle" />
    <Handle type="source" position={Position.Bottom} id="bottom" className="gc-flow-handle" style={{ bottom: 0 }} />
    <Handle type="source" position={Position.Top} id="top-source" className="gc-flow-handle" style={{ top: 0 }} />
  </>
)

const NODE_CLASS = 'gc-node relative flex flex-col gap-[5px] rounded-[10px] border border-[var(--gc-line)] p-[10px_11px] text-left [font:inherit] text-[var(--gc-text)] cursor-pointer transition-[border-color,box-shadow,transform] duration-[160ms]'
const NODE_TOP_CLASS = 'gc-node-top flex items-center justify-between gap-1.5'
const NODE_INDEX_CLASS = 'gc-node-index font-mono text-[10px] tracking-[0.06em] text-[var(--gc-muted)]'
const NODE_STATE_CLASS = 'gc-node-state text-[10px] text-[var(--gc-muted)]'
const NODE_MAIN_CLASS = 'gc-node-main flex min-w-0 items-center gap-1.5 [&_.anticon]:flex-none [&_.anticon]:text-[15px] [&_.anticon]:text-[var(--app-accent)]'
const NODE_TITLE_CLASS = 'overflow-hidden text-[12px] text-ellipsis whitespace-nowrap'
const NODE_META_CLASS = 'gc-node-meta flex min-w-0 items-center gap-[5px] text-[11px] text-[var(--gc-muted)]'
const NODE_META_TEXT_CLASS = 'overflow-hidden text-ellipsis whitespace-nowrap'
const NODE_VERSION_CLASS = 'gc-node-version flex-[0_0_auto] rounded-[5px] bg-[var(--app-surface-chip)] px-[5px] font-mono text-[10px] text-[var(--gc-muted)]'
const DOC_NODE_CLASS = 'gc-document-node flex min-h-[76px] flex-col items-start gap-1 rounded-[10px] border border-solid border-[var(--gc-line)] bg-[var(--gc-surface)] p-[10px_12px] text-left [font:inherit] text-[var(--gc-text)] cursor-pointer'
const LANE_EMPTY_CLASS = 'gc-lane-empty flex min-h-[76px] flex-col items-start gap-1 rounded-[10px] border border-dashed border-[var(--gc-line)] bg-[var(--gc-surface)] p-[10px_12px] text-left [font:inherit] text-[var(--gc-text)] cursor-pointer'
const NODE_CAPTION_CLASS = 'font-mono text-[10px] tracking-[0.06em] text-[var(--gc-blue)]'
const GROUP_CLASS = 'gc-flow-group relative box-border h-full w-full rounded-[10px] border border-transparent bg-[var(--gc-surface)] p-3.5'
const SPECIAL_CLASS = 'gc-flow-special box-border h-full w-full rounded-[10px] border border-transparent bg-transparent p-3.5'
const GROUP_HEADER_CLASS = 'gc-flow-group-header flex items-center gap-2 [&_small]:ml-auto [&_small]:text-[11px] [&_small]:text-[var(--app-surface-text-muted)] [&_strong]:text-[13px]'
const GROUP_SELECT_CLASS = 'gc-flow-group-select cursor-pointer border-0 bg-transparent p-0 text-left [font:inherit]'

function cardActions(data: CardActions) {
  return {
    onClick: (event: React.MouseEvent<HTMLButtonElement>) => data.onOpen(event.currentTarget),
    title: '打开',
  }
}

export function ChainGroup({ data }: NodeProps<GroupNode>) {
  return <section className={`${GROUP_CLASS}${data.kind === 'api' ? ' cursor-pointer' : ''}${data.active ? ' is-selected' : ''}`} aria-label={data.label}
    onClick={event => {
      if (!(event.target as Element).closest('button')) {
        data.onSelect?.(event.currentTarget.querySelector<HTMLButtonElement>('.gc-flow-group-select') ?? undefined)
      }
    }}>
    <svg className="gc-flow-group-outline" aria-hidden="true"><rect x="0" y="0" rx="10" /></svg>
    <div className={GROUP_HEADER_CLASS}>
      {data.onSelect ? <button type="button" className={`${GROUP_SELECT_CLASS} nodrag`} aria-label={`选择${data.label}分组`} aria-pressed={Boolean(data.active)} onClick={event => data.onSelect?.(event.currentTarget)}><strong>{data.label}</strong></button> : <strong>{data.label}</strong>}
      {data.kind === 'api' && data.matchChipLabel && data.onSelect ? (
        <button
          type="button"
          className="nodrag inline-flex h-[22px] cursor-pointer items-center gap-1 rounded-full border border-[var(--srf-accent-border)] bg-[var(--srf-accent-soft)] px-2 text-[11px] font-medium text-[var(--srf-accent-strong)] transition-colors hover:bg-[var(--app-accent-surface)] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--app-accent)]"
          aria-label={`管理接口匹配 · ${data.matchChipLabel}`}
          onClick={event => {
            event.stopPropagation()
            data.onSelect?.(event.currentTarget)
          }}
        >
          {data.matchRunning ? <LoadingOutlined className="text-[10px]" aria-hidden /> : null}
          <span>{data.matchChipLabel}</span>
        </button>
      ) : null}
      <small>{data.status}</small>
    </div>
    {data.unconfigured ? <div className="gc-flow-empty-card relative mt-2.5">{ports}<button type="button" className={`${LANE_EMPTY_CLASS} nodrag w-full min-h-[84px]`} disabled={data.readOnlyUnconfigured} onClick={event => data.onConfigure?.(event.currentTarget)}><span className={NODE_CAPTION_CLASS}>未开始</span><strong className="text-[12px]">开始{data.label}</strong><small className="text-[11px] text-[var(--gc-muted)]">{data.readOnlyUnconfigured ? '等待有编辑权限的成员初始化生成流程' : data.kind === 'api' ? '打开统一接口配置，管理接口清单' : '先完成生成设置，再运行首阶段'}</small></button></div> : null}
  </section>
}

export function StageCard({ data }: NodeProps<StageNode>) {
  const { stage } = data
  const Icon = stage.stage === 'ui_surface' ? AppstoreOutlined : stage.stage === 'ui_design' ? ProfileOutlined : stage.stage === 'api_design' ? BranchesOutlined : stage.stage === 'case_names' ? UnorderedListOutlined : FileTextOutlined
  const running = stage.state === 'running'
  const summary = running && stage.moduleGeneration
    ? stage.moduleGeneration.status === 'reviewing' ? '正在独立复核测试点'
      : stage.moduleGeneration.status === 'revising' ? '正在修订测试点'
        : `已完成 ${stage.moduleGeneration.modules.filter(module => module.status === 'completed').length}/${stage.moduleGeneration.modules.length} ${stage.moduleGeneration.stage === 'case_names' ? '个分组' : '个模块'}`
    : running ? '等待本次结果' : stage.blockedReason
      || (stage.state === 'approved' ? '已有当前采用内容' : stage.state === 'draft' ? '已有候选内容' : stage.state === 'invalid' ? '当前内容需重新确认' : stage.state === 'failed' ? stage.errorMessage || '本次生成失败' : '暂无产物')
  return <div className="gc-flow-stage relative w-full">{ports}
    {stage.stage === 'detailed_cases' ? <Handle type="target" position={Position.Bottom} id={historyInputHandle} className="gc-flow-handle" style={{ bottom: 0 }} /> : null}
    <button type="button" className={`${NODE_CLASS} ${generationStageClass(stage)}${data.active ? ' is-selected' : ''}`} {...cardActions(data)} aria-label={`${stage.label} · ${generationStageLabel(stage)}`} aria-pressed={data.active} aria-busy={stage.state === 'running'}>
    <span className={NODE_TOP_CLASS}><span className={NODE_INDEX_CLASS}>{String((data.displayOrder ?? stage.order) + 1).padStart(2, '0')}</span><span className={NODE_STATE_CLASS}>{stage.state === 'running' ? <LoadingOutlined className="gc-running-indicator" aria-hidden /> : null}{generationStageLabel(stage)}</span></span>
    <span className={NODE_MAIN_CLASS}><Icon aria-hidden /><strong className={NODE_TITLE_CLASS}>{stage.label}</strong></span><span className={NODE_META_CLASS}><span className={NODE_META_TEXT_CLASS}>{preparationLabel(stage) ?? summary}</span></span>
  </button></div>
}

export function SpecialCard({ data }: NodeProps<SpecialNode>) {
  const doc = data.kind === 'content'
  return <section className={`${SPECIAL_CLASS}${doc ? ' is-document relative border-0 p-0' : ''}`} aria-label={doc ? '需求文档' : '代码风险'}>{doc ? ports : null}
    {!doc ? <div className={GROUP_HEADER_CLASS}><strong>代码风险</strong><small>独立分析链</small></div> : null}
    <button type="button" className={`${doc ? DOC_NODE_CLASS : LANE_EMPTY_CLASS}${data.active ? ' is-selected' : ''} ${doc ? 'mt-0' : 'mt-2.5'} w-full min-h-[72px]`} aria-pressed={data.active} {...cardActions(data)}>
      <span className={NODE_CAPTION_CLASS}>{doc ? '需求材料' : '独立'}</span><strong className="text-[12px]">{doc ? <><FileTextOutlined aria-hidden /> 查看需求文档</> : '代码风险分析'}</strong><small className="text-[11px] text-[var(--gc-muted)]">{doc ? '生成链读取这里的最新正文' : '查看代码风险运行报告'}</small>
    </button>
  </section>
}

export function RelationsCard({ data }: NodeProps<RelationsNode>) {
  return <div className="gc-flow-stage relative w-full">{ports}
    <button type="button" className={`${NODE_CLASS} is-derived${data.active ? ' is-selected' : ''}`} {...cardActions(data)}
      aria-label="用例图谱 · 派生" aria-pressed={data.active}>
      <span className={NODE_TOP_CLASS}><span className={NODE_INDEX_CLASS}>{data.index}</span><span className={NODE_STATE_CLASS}>派生</span></span>
      <span className={NODE_MAIN_CLASS}><ApartmentOutlined aria-hidden /><strong className={NODE_TITLE_CLASS}>用例图谱</strong></span>
      <span className={NODE_META_CLASS}><span className={NODE_META_TEXT_CLASS}>完整用例的关联图</span></span>
    </button>
  </div>
}

/** 仓库画像不是生成链阶段，但在需求分析分组内复用阶段卡片的尺寸、状态和运行动画，并承载仓库角色与接口匹配双状态。 */
export function ProfileCard({ data }: NodeProps<ProfileNode>) {
  const hasSubChips = Boolean(data.roleSummary || data.matchSummary)
  const subChipClass = 'nodrag inline-flex min-w-0 flex-1 cursor-pointer items-center justify-center gap-0.5 truncate rounded-[5px] border border-[var(--app-surface-border)] bg-[var(--app-surface)] px-1 py-0.5 text-[10px] leading-[13px] text-[var(--gc-muted)] transition-colors hover:border-[var(--app-accent)] hover:text-[var(--app-accent)] focus-visible:outline-2 focus-visible:outline-offset-1 focus-visible:outline-[var(--app-accent)]'
  return <div className="gc-flow-stage relative w-full">
    <Handle type="target" position={Position.Left} className="gc-flow-handle" />
    <Handle type="target" position={Position.Top} id="top" className="gc-flow-handle" style={{ top: 0 }} />
    <Handle type="source" position={Position.Right} id="right" className="gc-flow-handle" />
    <Handle type="source" position={Position.Bottom} id="bottom" className="gc-flow-handle" style={{ bottom: 0 }} />
    <button type="button" className={`${NODE_CLASS} ${data.statusClass}${data.active ? ' is-selected' : ''}${hasSubChips ? ' pb-[28px]' : ''}`} {...cardActions(data)}
      aria-label={`仓库画像 · ${data.statusLabel}`} aria-pressed={data.active} aria-busy={data.running}>
      <span className={NODE_TOP_CLASS}><span className={NODE_INDEX_CLASS}>{data.index}</span><span className={NODE_STATE_CLASS}>{data.running ? <LoadingOutlined className="gc-running-indicator" aria-hidden /> : null}{data.statusLabel}</span></span>
      <span className={NODE_MAIN_CLASS}><ApartmentOutlined aria-hidden /><strong className={NODE_TITLE_CLASS}>仓库画像</strong></span>
      {!hasSubChips ? (
        <span className={NODE_META_CLASS}>{data.versionLabel ? <span className={NODE_VERSION_CLASS}>{data.versionLabel}</span> : null}<span className={NODE_META_TEXT_CLASS}>{data.meta}</span></span>
      ) : null}
    </button>
    {hasSubChips ? (
      <div className="nodrag absolute inset-x-[7px] bottom-[6px] z-[2] flex items-center gap-1">
        <button
          type="button"
          className={subChipClass}
          aria-label={`仓库角色 · ${data.roleSummary ?? data.meta}`}
          title={`仓库角色：${data.roleSummary ?? data.meta}`}
          onClick={event => {
            event.stopPropagation()
            if (data.onOpenTab) data.onOpenTab('profile', event.currentTarget)
            else data.onOpen(event.currentTarget)
          }}
        >
          <span className="truncate">{data.roleSummary ?? data.meta}</span>
        </button>
        <button
          type="button"
          className={subChipClass}
          aria-label={`接口匹配 · ${data.matchSummary ?? '未配置'}`}
          title={`接口匹配：${data.matchSummary ?? '未配置'}`}
          onClick={event => {
            event.stopPropagation()
            if (data.onOpenTab) data.onOpenTab('match', event.currentTarget)
            else data.onOpen(event.currentTarget)
          }}
        >
          {data.matchRunning ? <LoadingOutlined className="text-[9px]" aria-hidden /> : null}
          <span className="truncate">{data.matchSummary ?? '未配置'}</span>
        </button>
      </div>
    ) : null}
  </div>
}
