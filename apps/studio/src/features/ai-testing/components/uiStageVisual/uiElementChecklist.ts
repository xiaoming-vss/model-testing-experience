export type HarvestControl = {
  tag: string
  scope: 'page' | 'dialog'
  label?: string
  locator?: Locator
  evidence?: HarvestEvidence
  targetNames?: string[]
}

export type HarvestState = {
  route: string
  state: string
  stateMarker?: string
  scope?: 'page' | 'dialog'
  reached: boolean
  truncated?: boolean
  reason?: string
  durationMs?: number
  controls?: HarvestControl[]
}

type Locator = { locatorType: string; locatorValue: string }
type HarvestEvidence = { matches: number; tag: string; label?: string }
type Evidence = { matches: number; tag: string; label: string }
export type Item = {
  name: string
  route: string
  state: string
  scope: string
  status: 'reuse' | 'new' | 'repair' | 'unresolved'
  sourceRef: string
  materialRefs: string[]
  reason: string
  locator?: Locator
  libraryElement?: Locator & { elementId: string; version: number }
  evidence?: Evidence
  oldEvidence?: Evidence
  parameters?: { name: string; description: string }[]
}
export type Checklist = {
  schemaVersion: 'ui_element_checklist/1.0'
  materialCandidateId: string
  items: Item[]
  gaps: string[]
  harvest?: HarvestState[]
}

export function parseUiElementChecklist(content: string | null | undefined): Checklist | null {
  if (!content) return null
  try {
    const data = JSON.parse(content) as Checklist | null
    return data?.schemaVersion === 'ui_element_checklist/1.0'
      && Array.isArray(data.items) && Array.isArray(data.gaps) ? data : null
  } catch {
    return null
  }
}

export function surfaceMaterialCandidateId(content: string | null | undefined): string | undefined {
  if (!content) return undefined
  try {
    const value = JSON.parse(content) as { materialCandidateId?: unknown }
    return typeof value.materialCandidateId === 'string' ? value.materialCandidateId : undefined
  } catch {
    return undefined
  }
}
