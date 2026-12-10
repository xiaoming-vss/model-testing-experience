import { useEffect, useState } from 'react'
import type { InterfaceConfigAttempt } from '../api/interfaceConfig.api'

export type CaptureActivityEntry = {
  key: string
  time: string
  tone: 'info' | 'ok' | 'warn' | 'error'
  text: string
}

const WARNING_MESSAGES: Record<string, string> = {
  partial_catalog: '部分关联仓库的接口目录未完整查询，当前清单可能遗漏接口，请按需从项目接口库手动添加。',
  direct_reference_unresolved: '需求中部分接口引用未能自动唯一确认，请核对清单并从项目接口库手动补充。',
  catalog_changed: '部分接口定义在捕获后发生变更，请核对当前接口清单。',
  base_interface_unavailable: '原基准中的部分接口已不可用，请核对当前接口清单。',
}

export function formatAttemptWarnings(warnings?: string[]) {
  if (!warnings?.length) return []
  const seen = new Set<string>()
  const messages: string[] = []
  for (const code of warnings) {
    const text = WARNING_MESSAGES[code] ?? '部分仓库或接口未能纳入本次捕获范围，请核对清单并按需从项目接口库手动添加。'
    if (!seen.has(text)) {
      seen.add(text)
      messages.push(text)
    }
  }
  return messages
}

function nowTimeLabel() {
  const now = new Date()
  return [now.getHours(), now.getMinutes(), now.getSeconds()]
    .map(part => String(part).padStart(2, '0'))
    .join(':')
}

function describeAttemptEvent(attempt?: InterfaceConfigAttempt | null): Omit<CaptureActivityEntry, 'time'> | undefined {
  if (!attempt) return undefined
  const shortId = attempt.attemptId.slice(0, 8)
  if (attempt.status === 'queued') {
    return { key: `${attempt.attemptId}:queued`, tone: 'info', text: `尝试 ${shortId} 已入队，等待 AI Worker 领取纯接口捕获任务…` }
  }
  if (attempt.status === 'running') {
    return { key: `${attempt.attemptId}:running`, tone: 'info', text: `尝试 ${shortId} 正在运行，AI Worker 正在读取关联接口库并匹配需求接口…` }
  }
  if (attempt.status === 'succeeded') {
    const suffix = attempt.candidateId ? `（候选 ${attempt.candidateId.slice(0, 8)}）` : ''
    return { key: `${attempt.attemptId}:succeeded`, tone: 'ok', text: `尝试 ${shortId} 捕获完成${suffix}。` }
  }
  if (attempt.status === 'empty') {
    return { key: `${attempt.attemptId}:empty`, tone: 'warn', text: `尝试 ${shortId} 已完成，未自动命中关联接口（0 命中）。` }
  }
  return { key: `${attempt.attemptId}:failed:${attempt.errorCode ?? ''}`, tone: 'error', text: `尝试 ${shortId} 未完成：${attempt.errorMessage || '自动捕获失败'}` }
}

/** Track real observed attempt transitions from existing attempt queries; never fabricate synthetic logs. */
export function useAttemptActivityLog(attempt?: InterfaceConfigAttempt | null, running = false) {
  const [state, setState] = useState<{ attemptId?: string; entries: CaptureActivityEntry[] }>({ entries: [] })
  const attemptId = attempt?.attemptId
  const status = attempt?.status
  const candidateId = attempt?.candidateId
  const errorCode = attempt?.errorCode
  const errorMessage = attempt?.errorMessage
  const warningsKey = (attempt?.warnings ?? []).join(',')

  useEffect(() => {
    if (!attemptId || !status) return
    const snapshot: InterfaceConfigAttempt = {
      attemptId, status, candidateId, errorCode, errorMessage,
      warnings: warningsKey ? warningsKey.split(',') : [],
    }
    const event = describeAttemptEvent(snapshot)
    if (!event) return
    setState(previous => {
      const base = previous.attemptId === attemptId ? previous.entries : []
      if (base.some(item => item.key === event.key)) return previous
      const next: CaptureActivityEntry[] = [...base, { ...event, time: nowTimeLabel() }]
      for (const warning of formatAttemptWarnings(snapshot.warnings)) {
        const warnKey = `${attemptId}:warn:${warning}`
        if (!next.some(item => item.key === warnKey)) {
          next.push({ key: warnKey, time: nowTimeLabel(), tone: 'warn', text: warning })
        }
      }
      return { attemptId, entries: next }
    })
  }, [attemptId, status, candidateId, errorCode, errorMessage, warningsKey])

  if (attemptId && state.attemptId === attemptId && state.entries.length) return state.entries
  if (running) {
    return [{ key: 'pending-start', time: nowTimeLabel(), tone: 'info' as const, text: '正在等待服务端返回本次接口捕获尝试状态…' }]
  }
  return []
}
