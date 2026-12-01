import { CheckCircleOutlined, CloseCircleOutlined, LoadingOutlined, PauseCircleOutlined } from '@ant-design/icons'
import type { PhaseState, StagePhase } from './moduleGenerationProgress'
import { phaseStateClassName, toneClassName } from './moduleGenerationProgressClasses'
import styles from '../styles/module-generation-progress.module.css'

export function ModuleGenerationProgressPhases({ phases }: { phases: StagePhase[] }) {
  return (
    <ol aria-label="阶段进度" className={`${styles.phases} ${phases.length === 4 ? styles.phases4 : styles.phases3}`}>
      {phases.map(phase => (
        <li
          key={phase.key}
          aria-current={phase.state === 'active' ? 'step' : undefined}
          className={`${styles.phase} ${phaseStateClassName(phase.state)} ${toneClassName(phase.tone)}`}
        >
          <span aria-hidden className={styles.node}>
            {phase.state === 'pending' ? <span className={styles.dot} /> : <PhaseIcon state={phase.state} />}
          </span>
          <span className="flex min-w-0 flex-col gap-y-0.5">
            <span className={`${styles.name} text-[13px] leading-[1.5] ${phase.state === 'active' ? 'font-semibold' : 'font-medium'}`}>{phase.name}</span>
            <span className={`${styles.meta} text-[12px] leading-[1.5]`}>{phase.meta}</span>
          </span>
        </li>
      ))}
    </ol>
  )
}

function PhaseIcon({ state }: { state: PhaseState }) {
  const Icon = state === 'done' ? CheckCircleOutlined
    : state === 'active' ? LoadingOutlined
      : state === 'failed' ? CloseCircleOutlined : PauseCircleOutlined
  return <Icon className="text-[12px]" />
}
