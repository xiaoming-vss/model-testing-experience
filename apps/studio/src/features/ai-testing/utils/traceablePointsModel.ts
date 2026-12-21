import { toRecord, toRecordArray } from '@/shared/utils/value'
import { toDisplayText } from './functionalOutput'

export const TRACEABLE_REF_FIELDS = [
  { field: 'materialBlockIds', label: '材料块' },
  { field: 'testObjectIds', label: '测试对象' },
  { field: 'impactAreaIds', label: '影响范围' },
  { field: 'riskIds', label: '风险' },
  { field: 'materialQuestionIds', label: '材料问题' },
  { field: 'scopeQuestionIds', label: '分析问题' },
] as const

export type TraceableRefField = (typeof TRACEABLE_REF_FIELDS)[number]['field']
export type TraceableRefs = Record<TraceableRefField, string[]>

export type PointAssertion = {
  id: string
  check: string
  materialBlockIds: string[]
  exclusionReason?: string
  needsReview?: boolean
  reviewReason?: string
}

export type PointDraft = {
  title: string
  entry: string
  precondition: string
  assertions: PointAssertion[]
}

export type TraceablePoint = PointDraft & {
  /** 产物内 ID 仅用于内部关联和搜索，不在界面显示。 */
  id: string
  rawId: string
  basis: string
  confirmedCriteria?: { condition?: string; expectedResult?: string }
  module: string
  scene: string
  moduleId: string
  sceneId: string
  derived: boolean
  refs: TraceableRefs
  refCount: number
}

export type TraceableScene = {
  id: string
  title: string
  moduleId: string
  points: TraceablePoint[]
}

export type TraceableModule = {
  id: string
  title: string
  scenes: TraceableScene[]
  points: TraceablePoint[]
}

export type TraceableIssue = {
  index: number
  kind: string
  targetType: string
  targetId: string
  issue: string
  suggestion: string
  pointId?: string
  sceneId?: string
}

export type TraceablePointsModel = {
  artifact: Record<string, unknown>
  modules: TraceableModule[]
  points: TraceablePoint[]
  pointById: Map<string, TraceablePoint>
  sceneById: Map<string, TraceableScene>
  issues: TraceableIssue[]
  blocks: Record<string, unknown>[]
  blockById: Map<string, Record<string, unknown>>
  sources: Record<string, unknown>[]
  sourceById: Map<string, Record<string, unknown>>
  reviewStatus: string
  reviewLabel: string
}

const REVIEW_LABELS: Record<string, string> = {
  independent_reviewed: '独立审查通过',
  independent_review_failed: '独立审查未通过',
  self_review_only: '仅完成自审',
}

export function traceableReviewLabel(status: string) {
  return REVIEW_LABELS[status] ?? '审查状态未知'
}

export function traceableRefValues(record: Record<string, unknown>, field: TraceableRefField) {
  return Array.isArray(record[field]) ? record[field].map(toDisplayText).filter(Boolean) : []
}

export function traceableRefs(record: Record<string, unknown>): TraceableRefs {
  return TRACEABLE_REF_FIELDS.reduce((result, { field }) => {
    result[field] = traceableRefValues(record, field)
    return result
  }, {} as TraceableRefs)
}

function countRefs(refs: TraceableRefs) {
  return TRACEABLE_REF_FIELDS.reduce((sum, { field }) => sum + refs[field].length, 0)
}

export function buildTraceablePointsModel(content: string, materialContent?: string): TraceablePointsModel | null {
  let artifactValue: unknown
  let materialValue: unknown
  try { artifactValue = JSON.parse(content) } catch { return null }
  try { materialValue = materialContent ? JSON.parse(materialContent) : undefined } catch { materialValue = undefined }

  const artifact = toRecord(artifactValue)
  if (!artifact || artifact.artifactType !== 'traceable_test_points' || artifact.schemaVersion !== '2.0') return null
  const material = toRecord(materialValue)

  const moduleGroups = new Map<string, { id: string; title: string; scenes: Map<string, TraceableScene> }>()
  const points: TraceablePoint[] = []
  const pointById = new Map<string, TraceablePoint>()
  const sceneById = new Map<string, TraceableScene>()

  toRecordArray(artifact.testPoints).forEach((point, index) => {
    const rawId = toDisplayText(point.id)
    const id = rawId || `point-${index}`
    const title = toDisplayText(point.title) || '未命名测试点'
    const moduleTitle = toDisplayText(point.module) || '未分组模块'
    const sceneTitle = toDisplayText(point.dimension) || '未分组场景'
    let moduleGroup = moduleGroups.get(moduleTitle)
    if (!moduleGroup) {
      moduleGroup = { id: `module-${moduleGroups.size}`, title: moduleTitle, scenes: new Map() }
      moduleGroups.set(moduleTitle, moduleGroup)
    }
    let scene = moduleGroup.scenes.get(sceneTitle)
    if (!scene) {
      scene = {
        id: `${moduleGroup.id}-scene-${moduleGroup.scenes.size}`,
        title: sceneTitle,
        moduleId: moduleGroup.id,
        points: [],
      }
      moduleGroup.scenes.set(sceneTitle, scene)
      sceneById.set(scene.id, scene)
    }
    const refs = traceableRefs(point)
    const entry: TraceablePoint = {
      id,
      rawId,
      title,
      entry: toDisplayText(point.entry),
      precondition: toDisplayText(point.precondition),
      assertions: toRecordArray(point.assertions) as PointAssertion[],
      basis: toDisplayText(point.basis),
      confirmedCriteria: toRecord(point.confirmedCriteria) ?? undefined,
      module: moduleTitle,
      scene: sceneTitle,
      moduleId: moduleGroup.id,
      sceneId: scene.id,
      derived: point.basis === 'derived',
      refs,
      refCount: countRefs(refs),
    }
    points.push(entry)
    pointById.set(entry.id, entry)
    scene.points.push(entry)
  })

  const modules: TraceableModule[] = [...moduleGroups.values()].map(group => {
    const scenes = [...group.scenes.values()]
    return {
      id: group.id,
      title: group.title,
      scenes,
      points: scenes.flatMap(scene => scene.points),
    }
  })

  const assertionParents = new Map(points.flatMap(point => point.assertions.map(item => [item.id, point] as const)))
  const issues: TraceableIssue[] = toRecordArray(artifact.reviewIssues).map((issue, index) => {
    const targetType = toDisplayText(issue.targetType)
    const targetId = toDisplayText(issue.targetId)
    const point = targetType === 'testPoint' ? pointById.get(targetId)
      : targetType === 'assertion' ? assertionParents.get(targetId) : undefined
    return {
      index,
      kind: toDisplayText(issue.kind),
      targetType,
      targetId,
      issue: toDisplayText(issue.issue) || '未记录问题描述',
      suggestion: toDisplayText(issue.suggestion),
      ...(point ? { pointId: point.id, sceneId: point.sceneId } : {}),
    }
  })

  const blocks = toRecordArray(material?.materialBlocks)
  const sources = toRecordArray(material?.sources)
  const reviewStatus = toDisplayText(artifact.reviewStatus)

  return {
    artifact,
    modules,
    points,
    pointById,
    sceneById,
    issues,
    blocks,
    blockById: new Map(blocks.map(block => [toDisplayText(block.id), block])),
    sources,
    sourceById: new Map(sources.map(source => [toDisplayText(source.id), source])),
    reviewStatus,
    reviewLabel: traceableReviewLabel(reviewStatus),
  }
}
