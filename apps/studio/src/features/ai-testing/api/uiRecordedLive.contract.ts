export type UiRecordedLivePhaseName =
  | 'launching'
  | 'exploring'
  | 'replaying'
  | 'repairing'
  | 'finishing'

export type UiRecordedLiveBox = {
  x: number
  y: number
  width: number
  height: number
}

export type UiRecordedLiveViewport = {
  width: number
  height: number
}

export type UiRecordedLiveFrame = {
  mime: 'image/jpeg' | 'image/png'
  data: string
  width: number
  height: number
  deviceWidth: number
  deviceHeight: number
  currentUrl?: string
  ts?: number
}

export type UiRecordedLivePhaseEvent = {
  phase: UiRecordedLivePhaseName
  caseIndex: number
  totalCases: number
  functionCaseId: string
  functionCaseTitle: string
  repairRound: number
  message?: string
  ts?: number
}

export type UiRecordedLiveStep = {
  phase: 'exploring' | 'replaying'
  functionCaseId: string
  repairRound?: number
  stepOrder: number
  stepName: string
  keyword: string
  locatorType?: string | null
  locatorValue?: string | null
  displayValue?: string | null
  status: 'running' | 'passed' | 'failed'
  durationMs?: number | null
  errorMessage?: string | null
  box?: UiRecordedLiveBox | null
  viewport?: UiRecordedLiveViewport | null
  masked?: boolean
  ts?: number
}

export type UiRecordedLiveSnapshot = {
  attemptId: string
  active: boolean
  phase: UiRecordedLivePhaseName
  caseIndex: number
  totalCases: number
  functionCaseId: string
  functionCaseTitle: string
  repairRound: number
  message?: string
  currentUrl?: string
  viewport?: UiRecordedLiveViewport | null
  activeStep?: UiRecordedLiveStep | null
  steps: UiRecordedLiveStep[]
  frame?: UiRecordedLiveFrame | null
}
