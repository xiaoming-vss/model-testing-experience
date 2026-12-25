import { LeftOutlined, RightOutlined } from '@ant-design/icons'
import { Button } from 'antd'

import { isRunPollingStatus } from '@/domain/runs/status'
import type { UiTestCaseRun } from '@/services/api'
import { StoredImage } from '@/shared/components/files/StoredFile'
import type { UiStepSnapshot } from '../utils/detailRunView'

export type UiDebugReplayStageProps = {
  run: UiTestCaseRun | null
  snapshots: UiStepSnapshot[]
  activeIndex: number
  onActiveIndexChange: (index: number) => void
  onStartDebug?: () => void
  canDebug?: boolean
  debugging?: boolean
}

const pillClass = 'rounded-full bg-[var(--srf-terminal-bar)] px-2.5 py-1 text-[var(--srf-terminal-title)]'
const dotClass = 'rounded-full bg-[var(--srf-tone-text,var(--srf-result-blocked))]'

function ReplayPlaceholder({ run, snapshots, onStartDebug, canDebug, debugging }: UiDebugReplayStageProps) {
  const message = !run
    ? '还没有调试运行记录，点击开始对当前用例发起一次独立调试运行'
    : snapshots.length
      ? '该步骤没有截图，可在测试集运行配置里改用「每个步骤后截图」'
      : isRunPollingStatus(run.status) ? '调试运行中，等待步骤执行完成…' : '本次运行还没有步骤结果'

  return (
    <div className="flex flex-col items-center gap-4 text-center text-[var(--srf-terminal-text)]">
      <span>{message}</span>
      {!run && onStartDebug && (
        <Button color="primary" variant="outlined" disabled={!canDebug} loading={debugging} onClick={onStartDebug}>
          立即调试运行
        </Button>
      )}
    </div>
  )
}

export function UiDebugReplayStage(props: UiDebugReplayStageProps) {
  const { snapshots, activeIndex, onActiveIndexChange } = props
  const activeSnapshot = snapshots[activeIndex]

  return (
    <div className="flex min-h-0 min-w-0 flex-1 flex-col bg-[var(--srf-terminal-bg)]">
      <div className="relative flex min-h-0 flex-1 items-center justify-center overflow-hidden bg-[var(--srf-terminal-surface)] p-3">
        {activeSnapshot?.screenshotPath ? (
          <StoredImage
            src={activeSnapshot.screenshotPath}
            alt={`${activeSnapshot.name} 的截图`}
            classNames={{ root: 'h-full w-full [&_img]:object-contain' }}
            className="flex h-full w-full items-center justify-center [&_img]:max-h-full [&_img]:max-w-full [&_img]:object-contain"
            preview={{ mask: '查看大图' }}
          />
        ) : <ReplayPlaceholder {...props} />}
        {activeSnapshot && (
          <div className="pointer-events-none absolute inset-x-3 top-3 flex items-center justify-between gap-2 font-mono text-xs">
            <div className={`${pillClass} flex min-w-0 items-center gap-1.5`}>
              <span aria-hidden="true" className={`${dotClass} size-2 flex-none tone-${activeSnapshot.tone}`} />
              <span className="truncate">
                Step {activeSnapshot.orderNo ?? activeIndex + 1}: {activeSnapshot.keyword || 'step'}（{activeSnapshot.name}）
              </span>
            </div>
            {activeSnapshot.durationText && <span className={`${pillClass} flex-none`}>{activeSnapshot.durationText}</span>}
          </div>
        )}
        {activeSnapshot?.errorMessage && (
          <div role="alert" className="absolute inset-x-3 bottom-3 max-h-1/3 overflow-auto rounded-md bg-[var(--srf-terminal-bar)] px-3 py-2 text-xs break-all text-[var(--srf-terminal-danger-text)]">
            {activeSnapshot.errorMessage}
          </div>
        )}
      </div>
      <ReplayTimeline snapshots={snapshots} activeIndex={activeIndex} onActiveIndexChange={onActiveIndexChange} />
    </div>
  )
}

type TimelineProps = Pick<UiDebugReplayStageProps, 'snapshots' | 'activeIndex' | 'onActiveIndexChange'>

function ReplayTimeline({ snapshots, activeIndex, onActiveIndexChange }: TimelineProps) {
  const total = snapshots.length
  const spacing = total > 1 ? 100 / (total - 1) : 100
  const progress = total > 1 ? activeIndex * spacing : total * 100

  return (
    <div className="flex-none border-t border-[var(--srf-divider)] bg-[var(--srf-card)] px-4 py-2.5">
      <div className="relative mx-2 mt-2 mb-3 h-1 rounded-full bg-[var(--srf-track)]">
        <div className="h-full rounded-full bg-[var(--srf-accent)]" style={{ width: `${progress}%` }} />
        {snapshots.map((snapshot, index) => (
          <button
            key={snapshot.key}
            type="button"
            className={`absolute top-1/2 flex size-6 -translate-1/2 cursor-pointer items-center justify-center rounded-full border-0 bg-transparent p-0 tone-${snapshot.tone}`}
            style={{ left: `${total > 1 ? index * spacing : 50}%`, maxWidth: `${spacing}%` }}
            aria-label={`跳转到第 ${snapshot.orderNo ?? index + 1} 步 ${snapshot.name}`}
            aria-current={index === activeIndex ? 'step' : undefined}
            onClick={() => onActiveIndexChange(index)}
          >
            <span className={`${dotClass} pointer-events-none flex-none border-2 border-[var(--srf-card)] ${index === activeIndex ? 'size-3.5 ring-2 ring-[var(--srf-accent)]' : 'size-2.5'}`} />
          </button>
        ))}
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs text-[var(--srf-text-secondary)]">
        <Button
          type="text" size="small" icon={<LeftOutlined />} aria-label="上一步"
          disabled={activeIndex <= 0} onClick={() => onActiveIndexChange(activeIndex - 1)}
        />
        <Button
          type="text" size="small" icon={<RightOutlined />} aria-label="下一步"
          disabled={activeIndex >= total - 1} onClick={() => onActiveIndexChange(activeIndex + 1)}
        />
        <span className="font-mono">{total === 0 ? '0 / 0' : `${activeIndex + 1} / ${total}`}</span>
        <span>{snapshots[activeIndex]?.durationText}</span>
        <span className="ml-auto text-[var(--srf-text-muted)]">点击进度点或右侧日志可联动定位</span>
      </div>
    </div>
  )
}
