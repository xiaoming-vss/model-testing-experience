import type { PhaseState, PhaseTone } from './moduleGenerationProgress'
import styles from '../styles/module-generation-progress.module.css'

const toneClasses: Record<PhaseTone, string> = {
  run: styles.toneRun,
  review: styles.toneReview,
  ok: styles.toneOk,
  warn: styles.toneWarn,
  bad: styles.toneBad,
  idle: styles.toneIdle,
}

const stateClasses: Record<PhaseState, string> = {
  done: styles.done,
  active: styles.active,
  pending: styles.pending,
  failed: styles.failed,
  canceled: styles.canceled,
}

export function toneClassName(tone: PhaseTone): string {
  return toneClasses[tone]
}

export function phaseStateClassName(state: PhaseState): string {
  return stateClasses[state]
}
