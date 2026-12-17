import { useState, type ReactNode } from 'react'
import { Alert, Button, Input, Select } from 'antd'
import type { Project } from '@/domain/projects/types'
import { ListEmptyState } from '@/shared/components/ListEmptyState'
import { ListSurface } from '@/shared/components/ListSurface'
import { agentApi, type Device, type Operation, type Pair } from '../api/agent.api'
import { PermissionMatrix } from './PermissionMatrix'
import { formatAgentTime } from './agentHubMeta'
import {
  agentBetweenWrapGap3Class,
  agentRowWrapGap25Class,
  agentRowWrapGap2Class,
  agentSecondaryTextClass,
  agentSectionSurfaceClass,
  agentStackXlClass,
  agentToolbarLeftClass,
  agentToolbarRightClass,
} from './agentHubClasses'

type DeviceProps = {
  projects: Project[]
  userName?: string
  enabled?: boolean
  busy: boolean
  notices: ReactNode
  perform: (task: () => Promise<void>) => Promise<void>
  onDecide: (requestId: string, pairs?: Pair[]) => void
}

export function DeviceApprovalSection({
  projects,
  userName,
  enabled,
  busy,
  notices,
  perform,
  onDecide,
}: DeviceProps) {
  const [code, setCode] = useState('')
  const [device, setDevice] = useState<Device & { code: string }>()
  const [pairs, setPairs] = useState<Pair[]>([])

  function inspect() {
    const submitted = code.trim()
    void perform(async () => {
      const result = await agentApi.inspect(submitted)
      setDevice({ ...result, code: submitted })
    })
  }

  return (
    <ListSurface
      ariaLabelledBy="agent-device-title"
      notices={notices}
      toolbar={(
        <div className="tp-list-toolbar">
          <div className={agentToolbarLeftClass}>
            <h2 id="agent-device-title" className="tp-list-title">设备码审批</h2>
            <span className={agentSecondaryTextClass}>
              核对终端发起的一次性短码并按项目授权，批准后有效期 24 小时
            </span>
          </div>
          {device ? (
            <div className={agentToolbarRightClass}>
              <Button disabled={busy} onClick={() => onDecide(device.requestId)}>拒绝请求</Button>
              <Button
                type="primary"
                loading={busy}
                disabled={!enabled || !pairs.length}
                onClick={() => onDecide(device.requestId, pairs)}
              >
                批准授权
              </Button>
            </div>
          ) : null}
        </div>
      )}
    >
      <div className={agentStackXlClass}>
        <div className={agentSectionSurfaceClass}>
          {!device ? (
            <div className={agentBetweenWrapGap3Class}>
              <div className={agentRowWrapGap2Class}>
                <Input
                  className="w-64 max-w-full font-mono"
                  aria-label="设备码"
                  placeholder="输入终端显示的设备码"
                  value={code}
                  disabled={busy}
                  onChange={event => setCode(event.target.value)}
                />
                <Button
                  type="primary"
                  disabled={!code.trim() || !enabled}
                  loading={busy}
                  onClick={inspect}
                >
                  核对设备
                </Button>
              </div>
              <span className={agentSecondaryTextClass}>
                当前身份：{userName} · {window.location.origin}
              </span>
            </div>
          ) : (
            <Alert
              type="warning"
              showIcon
              title={`仅批准本人发起的请求 · ${device.clientName}`}
              description={`账号 ${userName ?? ''} · 站点 ${window.location.origin} · 设备码 ${device.code} · 请求截止 ${formatAgentTime(device.expiresAt)} · 授权有效期 24 小时`}
              action={(
                <Button size="small" disabled={busy} onClick={() => { setDevice(undefined); setPairs([]) }}>
                  更换设备码
                </Button>
              )}
            />
          )}
        </div>

        {device ? (
          <PermissionMatrix
            projects={projects}
            supportedOperations={device.operations}
            pairs={pairs}
            busy={busy}
            onChange={setPairs}
          />
        ) : (
          <ListEmptyState description="在上方输入终端显示的设备码并点击「核对设备」后，可在此按项目授予权限" />
        )}
      </div>
    </ListSurface>
  )
}

type PatProps = {
  projects: Project[]
  supportedOperations: readonly Operation[]
  userName?: string
  enabled?: boolean
  busy: boolean
  name: string
  days: number
  notices: ReactNode
  onNameChange: (value: string) => void
  onDaysChange: (value: number) => void
  onCreate: (pairs: Pair[]) => void
}

export function PatIssuanceSection({
  projects,
  supportedOperations,
  userName,
  enabled,
  busy,
  name,
  days,
  notices,
  onNameChange,
  onDaysChange,
  onCreate,
}: PatProps) {
  const [pairs, setPairs] = useState<Pair[]>([])
  return (
    <ListSurface
      ariaLabelledBy="agent-pat-title"
      notices={notices}
      toolbar={(
        <div className="tp-list-toolbar">
          <div className={agentToolbarLeftClass}>
            <h2 id="agent-pat-title" className="tp-list-title">签发 PAT</h2>
            <span className={agentSecondaryTextClass}>
              适用于 CI 或无人值守脚本；明文令牌仅在创建时展示一次
            </span>
          </div>
          <div className={agentToolbarRightClass}>
            <Button
              type="primary"
              loading={busy}
              disabled={!enabled || !pairs.length || !name.trim()}
              onClick={() => onCreate(pairs)}
            >
              创建令牌
            </Button>
          </div>
        </div>
      )}
    >
      <div className={agentStackXlClass}>
        <div className={agentSectionSurfaceClass}>
          <div className={agentBetweenWrapGap3Class}>
            <div className={agentRowWrapGap25Class}>
              <Input
                className="w-72 max-w-full"
                aria-label="令牌名称"
                maxLength={80}
                placeholder="用途或任务名称"
                value={name}
                onChange={event => onNameChange(event.target.value)}
              />
              <Select
                aria-label="有效期"
                className="w-28"
                value={days}
                onChange={onDaysChange}
                options={[1, 7, 30].map(n => ({ value: n, label: `${n} 天` }))}
              />
            </div>
            <span className={agentSecondaryTextClass}>
              {userName} · {window.location.origin}
            </span>
          </div>
        </div>

        <PermissionMatrix
          projects={projects}
          supportedOperations={supportedOperations}
          pairs={pairs}
          busy={busy}
          onChange={setPairs}
        />
      </div>
    </ListSurface>
  )
}
