import { InfoCircleOutlined } from '@ant-design/icons'
import { Button, Drawer, Tag } from 'antd'
import { useMemo, useState } from 'react'
import type { DependencyGraph, DependencyValidation } from '../api/apiDependency.contract'
import { matchCardNoteClass, matchColumnClass, matchMetaRowClass, matchTinyMutedClass } from './interfaceConfigMatchLayout'

type PreflightKind = 'input' | 'state' | 'business'
type PreflightStatus = 'ready' | 'check' | 'manual'
type PreflightRow = {
  id: string
  kind: PreflightKind
  scenarioId: string
  scenarioTitle: string
  stepId?: string
  stepName?: string
  condition: string
  note?: string
  status: PreflightStatus
}

const kindOrder: PreflightKind[] = ['input', 'state', 'business']
const kindLabels: Record<PreflightKind, string> = { input: '输入', state: '状态前置', business: '业务前置' }
const statusLabels: Record<PreflightStatus, { label: string; color: string }> = {
  ready: { label: '已配置', color: 'success' },
  check: { label: '生成前核验', color: 'warning' },
  manual: { label: '需人工说明', color: 'processing' },
}
const STATE_GAP_CODES = new Set(['missing_state_condition', 'cross_request_state', 'runtime_state_unverified'])

type Props = {
  graph: DependencyGraph
  validation?: DependencyValidation | null
  label: (interfaceId: string) => string
  onLocate?: (scenarioId: string, stepId?: string) => void
}

function buildRows(graph: DependencyGraph, validation: DependencyValidation | null | undefined, label: (id: string) => string) {
  const rows: PreflightRow[] = []
  graph.scenarios.forEach(scenario => {
    const stepName = (stepId?: string | null) => {
      const step = stepId ? scenario.steps.find(item => item.stepId === stepId) : undefined
      return step ? label(step.interfaceId) : undefined
    }
    const add = (row: Omit<PreflightRow, 'scenarioTitle'>) => rows.push({
      ...row, scenarioTitle: scenario.title,
    })
    scenario.inputs.forEach((input, index) => add({
      id: `${scenario.scenarioId}:input:${index}`, kind: 'input', scenarioId: scenario.scenarioId,
      stepId: input.stepId, stepName: stepName(input.stepId),
      condition: `${input.name} → ${input.toPointer}`, note: '场景输入', status: 'ready',
    }))
    scenario.dependencies.forEach(edge => {
      if (edge.kind !== 'state' || !edge.condition) return
      add({
        id: `${scenario.scenarioId}:state:${edge.dependencyId}`, kind: 'state', scenarioId: scenario.scenarioId,
        stepId: edge.toStepId, stepName: stepName(edge.toStepId),
        condition: `${edge.condition.pointer} == ${JSON.stringify(edge.condition.equals)}`,
        note: '已配置可执行断言', status: 'ready',
      })
    })
    scenario.businessReviews?.forEach(review => add({
      id: `${scenario.scenarioId}:review:${review.constraintId}`, kind: 'business', scenarioId: scenario.scenarioId,
      stepId: review.stepId, stepName: stepName(review.stepId),
      condition: `人工说明：${review.note}`, note: review.constraintId, status: 'manual',
    }))
    const status = validation?.scenarios.find(item => item.scenarioId === scenario.scenarioId)
    status?.gaps.forEach((gap, index) => {
      const step = gap.stepId ? stepName(gap.stepId) : undefined
      const base = {
        id: `${scenario.scenarioId}:gap:${index}`,
        scenarioId: scenario.scenarioId,
        stepId: gap.stepId || undefined,
        stepName: step,
        condition: gap.detail,
        note: gap.field || undefined,
      }
      if (STATE_GAP_CODES.has(gap.code)) {
        add({ ...base, kind: 'state', status: 'check' })
        return
      }
      if (gap.code === 'unverified_business_precondition') {
        const external = gap.verificationMode === 'external_fact'
        add({ ...base, kind: 'business', status: external ? 'manual' : 'check' })
        return
      }
      if (gap.code === 'invalid_business_review') {
        add({ ...base, kind: 'business', status: 'check', condition: '人工说明已失效，需要在检查器撤销或重新说明' })
      }
    })
  })
  return rows
}

/**
 * Footer entry to the read-only preflight preview. Execution conditions are not
 * part of interface matching, so the page only states where they are checked.
 */
export function InterfaceConfigPreflight({ graph, validation, label, onLocate }: Props) {
  const [open, setOpen] = useState(false)
  const rows = useMemo(() => buildRows(graph, validation, label), [graph, validation, label])
  if (!rows.length) return null
  return <>
    <div className="flex flex-wrap items-center gap-2 rounded-[10px] border border-[var(--srf-card-border)] bg-[var(--srf-card)] px-3 py-2 text-[11.5px] text-[var(--srf-text-muted)]">
      <InfoCircleOutlined aria-hidden />
      <span className="min-w-[220px] flex-1">
        场景执行条件（输入、状态前置、业务前置）将在生成前检查，本阶段只处理接口匹配。
      </span>
      <Button size="small" type="link" className="h-auto px-0" onClick={() => setOpen(true)}>
        预览生成前检查（{rows.length} 项）
      </Button>
    </div>
    <Drawer open={open} placement="right" title="生成前检查"
      styles={{ wrapper: { width: 'min(430px, 100vw)' } }}
      onClose={() => setOpen(false)} className="interface-config-preflight"
      extra={<Tag color="warning" className="m-0">本阶段不处理</Tag>}>
      <div className="flex flex-col gap-3 text-xs">
        <p className="m-0 text-[11.5px] leading-[1.7] text-[var(--srf-text-muted)]">
          生成前会逐场景检查输入、状态前置和业务前置。这里只做预览：本阶段只处理接口匹配，不编辑、不阻断采用。
        </p>
        {kindOrder.map(kind => {
          const group = rows.filter(row => row.kind === kind)
          if (!group.length) return null
          return <section key={kind} className={matchColumnClass} aria-label={kindLabels[kind]}>
            <h3 className="m-0 flex items-center gap-1.5 text-[11.5px] font-semibold">
              {kindLabels[kind]}
              <span className="rounded bg-[var(--srf-hover)] px-1 text-[9.5px] text-[var(--srf-text-muted)]">{group.length}</span>
            </h3>
            {group.map(row => <div key={row.id} className={`flex flex-col gap-1 ${matchCardNoteClass}`}>
              <span className={matchMetaRowClass}>
                <Tag className="m-0">{row.scenarioTitle}</Tag>
                {row.stepName ? <span>· {row.stepName}</span> : null}
                <Tag className="m-0" color={statusLabels[row.status].color}>{statusLabels[row.status].label}</Tag>
                {onLocate && <Button size="small" type="link" className="ms-auto h-auto p-0 text-[10.5px]"
                  onClick={() => { onLocate(row.scenarioId, row.stepId); setOpen(false) }}>在图中定位</Button>}
              </span>
              <code className="text-[11px] text-[var(--srf-text-secondary)] [overflow-wrap:anywhere]">{row.condition}</code>
              {row.note ? <span className={`${matchTinyMutedClass} [overflow-wrap:anywhere]`}>{row.note}</span> : null}
            </div>)}
          </section>
        })}
        <p className="m-0 text-[11px] leading-[1.65] text-[var(--srf-text-muted)]">
          这些条件在生成阶段才需要可执行；本阶段不改图、不改接口配置。
        </p>
      </div>
    </Drawer>
  </>
}
