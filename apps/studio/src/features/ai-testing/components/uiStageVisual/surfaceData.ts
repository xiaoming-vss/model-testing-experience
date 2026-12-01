import { asArray, asNumber, asRecord, asString } from './uiStageVisualUtils'

export type SurfacePage = {
  pageId: string
  title: string
  route: string
}

export type SurfaceCondition = {
  description: string
  sourceRef?: string
}

export type SurfaceLocator = {
  locatorType?: string
  locatorValue?: string
  stability?: string
  confirmed?: boolean
  reason?: string
  evidenceType?: string
}

export type SurfaceVerification = {
  status: 'confirmed' | 'ambiguous' | 'missing' | 'not_checked' | 'runtime'
  matches: number
  tag: string
  label: string
  reason: string
  locator?: SurfaceLocator
}

export type SurfaceControl = {
  controlId: string
  pageId: string
  name: string
  type: string
  typeLabel: string
  visibleText: string
  sourceRef: string
  containerId: string
  conditions: SurfaceCondition[]
  locators: SurfaceLocator[]
  uniqueness: string
  origin: 'source' | 'runtime'
  verification: SurfaceVerification
  extra: Record<string, unknown>
}

export type SurfaceUnknown = {
  topic: string
  reason: string
  sourceRef: string
  affectedIds: string[]
}

export type SurfaceInteraction = {
  interactionId: string
  controlId: string
  description: string
  effect: string
  targetId: string
}

export type SurfaceData = {
  pages: SurfacePage[]
  controls: SurfaceControl[]
  unknowns: SurfaceUnknown[]
  interactions: SurfaceInteraction[]
}

function jsonArray(value: unknown): unknown[] {
  if (Array.isArray(value)) return value
  if (typeof value === 'string' && value.trim()) {
    try {
      const parsed = JSON.parse(value)
      return Array.isArray(parsed) ? parsed : []
    } catch {
      return []
    }
  }
  return []
}

export function parseSurface(raw: string): SurfaceData | null {
  let parsed: Record<string, unknown> | null
  try {
    parsed = asRecord(JSON.parse(raw))
  } catch {
    return null
  }
  if (!parsed) return null

  const pages = asArray<Record<string, unknown>>(parsed.pages).flatMap((page) => {
    const pageId = asString(page.pageId)
    if (!pageId) return []
    return [{
      pageId,
      title: asString(page.title) || pageId,
      route: asString(page.route) || '—',
    }]
  })

  const controls: SurfaceControl[] = asArray<Record<string, unknown>>(parsed.controls).flatMap((control, index) => {
    const controlId = asString(control.controlId)
    if (!controlId) return []
    const conditions = jsonArray(control.conditions).flatMap((condition) => {
      const record = asRecord(condition)
      const description = asString(record?.description)
      return description ? [{ description, sourceRef: asString(record?.sourceRef) || undefined }] : []
    })
    const locators = jsonArray(control.locatorCandidates).flatMap((candidate) => {
      const record = asRecord(candidate)
      const locatorValue = asString(record?.locatorValue)
      if (!record || !locatorValue) return []
      return [{
        locatorType: asString(record.locatorType) || undefined,
        locatorValue,
        stability: asString(record.stability) || undefined,
        confirmed: record.confirmed === true,
        reason: asString(record.reason) || undefined,
        evidenceType: asString(record.evidenceType) || undefined,
      }]
    })
    const verification = asRecord(control.verification)
    const status = asString(verification?.status)
    const verificationStatus = status === 'confirmed' || status === 'ambiguous' || status === 'missing' || status === 'not_checked'
      ? status : undefined
    return [{
      controlId,
      pageId: asString(control.pageId),
      name: asString(control.semanticName) || asString(control.visibleText) || controlId || `控件 ${index + 1}`,
      type: asString(control.controlType) || asString(control.role) || 'unknown',
      typeLabel: controlTypeLabel(asString(control.controlType) || asString(control.role)),
      visibleText: asString(control.visibleText),
      sourceRef: asString(control.sourceRef),
      containerId: asString(control.containerId),
      conditions,
      locators,
      uniqueness: asString(control.uniqueness) || 'unknown',
      origin: 'source' as const,
      verification: {
        status: (verificationStatus ?? 'not_checked') as 'confirmed' | 'ambiguous' | 'missing' | 'not_checked',
        matches: asNumber(verification?.matches, 0),
        tag: asString(verification?.tag),
        label: asString(verification?.label),
        reason: asString(verification?.reason),
        locator: asRecord(asRecord(verification?.locator)) ? {
          locatorType: asString(asRecord(verification?.locator)?.locatorType) || undefined,
          locatorValue: asString(asRecord(verification?.locator)?.locatorValue),
        } : undefined,
      },
      extra: asRecord(control.extra) ?? {},
    }]
  })

  const runtimeVerification = asRecord(parsed.runtimeVerification)
  const runtimeControls = asArray<Record<string, unknown>>(asRecord(runtimeVerification)?.controls).flatMap((control, index) => {
    const controlId = asString(control.runtimeControlId)
    if (!controlId) return []
    const locator = asRecord(control.locator)
    const locatorValue = asString(locator?.locatorValue)
    if (!locatorValue) return []
    const tag = asString(control.tag) || 'unknown'
    const label = asString(control.label)
    return [{
      controlId,
      pageId: asString(control.pageId),
      name: label || `未命名${controlTypeLabel(tag)} ${index + 1}`,
      type: tag,
      typeLabel: controlTypeLabel(tag),
      visibleText: label,
      sourceRef: '',
      containerId: asString(control.containerId),
      conditions: [],
      locators: [{
        locatorType: asString(locator?.locatorType) || undefined,
        locatorValue,
        stability: 'stable',
        confirmed: true,
        reason: '运行时补充',
        evidenceType: 'runtime',
      }],
      uniqueness: 'confirmed',
      origin: 'runtime' as const,
      verification: {
        status: 'runtime' as const,
        matches: asNumber(control.matches, 1),
        tag,
        label,
        reason: '源码未覆盖，运行时补充',
        locator: { locatorType: asString(locator?.locatorType) || undefined, locatorValue },
      },
      extra: {},
    }]
  })
  controls.push(...runtimeControls)

  const unknowns = asArray<Record<string, unknown>>(parsed.unknowns).flatMap((unknown) => {
    const topic = asString(unknown.topic)
    if (!topic) return []
    return [{
      topic,
      reason: asString(unknown.reason),
      sourceRef: asString(unknown.sourceRef),
      affectedIds: asArray<unknown>(unknown.affectedIds).map(asString).filter(Boolean),
    }]
  })

  const interactions = asArray<Record<string, unknown>>(parsed.interactions).flatMap((interaction) => {
    const interactionId = asString(interaction.interactionId)
    if (!interactionId) return []
    return [{
      interactionId,
      controlId: asString(interaction.controlId),
      description: asString(interaction.description),
      effect: asString(interaction.effect),
      targetId: asString(interaction.targetId),
    }]
  })

  return { pages, controls, unknowns, interactions }
}

export function controlTypeLabel(type: string): string {
  const labels: Record<string, string> = {
    button: '按钮',
    input: '输入框',
    textarea: '多行文本',
    select: '下拉',
    columnHeader: '表头',
    tableCell: '单元格',
    tab: '页签',
    pagination: '分页',
    checkbox: '勾选框',
    dateRange: '日期范围',
    readOnlyText: '只读文本',
    menuItem: '菜单项',
  }
  return labels[type] ?? type ?? '控件'
}
