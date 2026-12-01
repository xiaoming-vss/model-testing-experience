import {
  BranchesOutlined,
  ClockCircleOutlined,
  CopyOutlined,
  FileOutlined,
  FolderOutlined,
  InfoCircleOutlined,
  ProfileOutlined,
  WarningOutlined,
} from '@ant-design/icons'
import { Empty, Tooltip } from 'antd'
import type { ReactNode } from 'react'
import { cx } from '@/shared/utils/cx'
import { copyText } from '@/shared/utils/value'
import { formatCompactTime } from '@/utils/format'
import type { RepositoryProfile, RepositoryProfileRepository } from '../types'
import {
  averageProfileConfidence,
  formatProfileConfidence,
  profileConfidenceRatio,
  repositoryRoleMeta,
  summarizeProfileRoles,
} from '../utils/repositoryProfileDisplay'
import styles from '../styles/repository-profile.module.css'

const RING_CIRCUMFERENCE = 113.1

export function RepositoryProfileReportView({
  profile,
  profileErrors = {},
  candidateLabel,
  generatedAt,
}: {
  profile: RepositoryProfile
  profileErrors?: Record<string, string>
  candidateLabel?: string
  generatedAt?: string
}) {
  const repositories = profile.repositories ?? []
  if (!repositories.length) return <EmptyRepositoryProfile />

  const generatedAtLabel = formatCompactTime(generatedAt)
  return (
    <div className="mx-auto flex w-full max-w-[1160px] flex-col">
      <ProfileSummaryCard
        summary={profile.overallSummary}
        repositories={repositories}
        candidateLabel={candidateLabel}
        generatedAtLabel={generatedAtLabel}
      />
      <div className="mb-3 mt-[26px] flex flex-wrap items-center gap-x-2.5 gap-y-1">
        <h2 className="m-0 text-[14px] font-semibold text-[var(--app-surface-text)]">仓库角色</h2>
        <span
          className="inline-grid h-5 min-w-5 place-items-center rounded-full bg-[var(--app-accent-soft)] px-1.5 text-[11px] font-semibold tabular-nums text-[var(--app-accent)]"
          aria-label={`${repositories.length} 个仓库`}
        >
          {repositories.length}
        </span>
        <span className="ml-auto inline-flex items-center gap-1.5 text-[12px] text-[var(--app-surface-text-muted)] max-[560.01px]:ml-0 max-[560.01px]:basis-full">
          <InfoCircleOutlined aria-hidden />
          UI 生成按角色选择源码仓库
        </span>
      </div>
      <div className="flex flex-col gap-3">
        {repositories.map(repository => (
          <RepositoryCard
            key={repository.repositoryId}
            repository={repository}
            error={profileErrors[repository.repositoryId]}
          />
        ))}
      </div>
      <footer className="mt-5 flex items-start gap-1.5 border-t border-[var(--app-surface-divider)] pt-3.5 text-[11.5px] leading-[1.7] text-[var(--app-surface-text-muted)]">
        <InfoCircleOutlined className="mt-[2px] flex-none" aria-hidden />
        <span>仓库画像仅用于仓库定位与来源追溯，职责摘要不会注入生成内容。</span>
      </footer>
    </div>
  )
}

function ProfileSummaryCard({
  summary,
  repositories,
  candidateLabel,
  generatedAtLabel,
}: {
  summary: string
  repositories: RepositoryProfileRepository[]
  candidateLabel?: string
  generatedAtLabel?: string
}) {
  const roleSummary = summarizeProfileRoles(repositories)
  const averageConfidence = averageProfileConfidence(repositories)
  const averageLabel = averageConfidence === null ? null : formatProfileConfidence(averageConfidence)

  return (
    <section className="rounded-xl border border-[var(--app-surface-border)] bg-[var(--app-surface)]">
      <div className="flex flex-wrap items-center gap-2 px-[18px] pt-[15px] max-[720.01px]:px-3.5">
        <span
          className="inline-grid h-[26px] w-[26px] flex-none place-items-center rounded-lg border border-[var(--app-accent-border)] bg-[var(--app-accent-soft)] text-[15px] text-[var(--app-accent)]"
          aria-hidden="true"
        >
          <ProfileOutlined />
        </span>
        <h2 className="m-0 text-[14px] font-semibold text-[var(--app-surface-text)]">整体画像</h2>
        {candidateLabel || generatedAtLabel ? (
          <div className="ml-auto flex flex-wrap items-center gap-1.5">
            {candidateLabel ? (
              <span className="inline-flex h-5 items-center rounded-full border border-[var(--app-accent-border)] bg-[var(--app-accent-soft)] px-2 text-[11px] font-semibold text-[var(--app-accent)]">
                {candidateLabel}
              </span>
            ) : null}
            {generatedAtLabel ? (
              <span className="inline-flex items-center gap-1 text-[11.5px] tabular-nums text-[var(--app-surface-text-muted)]">
                <ClockCircleOutlined aria-hidden />
                {generatedAtLabel}
              </span>
            ) : null}
          </div>
        ) : null}
      </div>
      <div className="px-[18px] pb-[17px] pt-3 max-[720.01px]:px-3.5">
        <p className="m-0 text-balance text-[14.5px] leading-[1.95] tracking-[0.005em] text-[var(--app-surface-text)] [overflow-wrap:anywhere]">
          {summary || '暂无整体画像总结。'}
        </p>
        <dl className="mt-4 grid grid-cols-3 divide-x divide-[var(--app-surface-divider)] border-t border-[var(--app-surface-divider)] pt-3.5 max-[560.01px]:grid-cols-1 max-[560.01px]:divide-x-0 max-[560.01px]:divide-y">
          <ProfileStat label="关联仓库">
            <span className="flex items-baseline gap-1">
              <span className="text-[19px] font-semibold leading-[1.2] tabular-nums">{repositories.length}</span>
              <span className="text-[11px] text-[var(--app-surface-text-muted)]">个</span>
            </span>
          </ProfileStat>
          <ProfileStat label="角色分布">
            <span className="text-[12.5px] font-medium [overflow-wrap:anywhere]">{roleSummary}</span>
          </ProfileStat>
          <ProfileStat label="平均置信度">
            {averageLabel && averageConfidence !== null ? (
              <span className="block">
                <span className="block text-[19px] font-semibold leading-[1.2] tabular-nums">{averageLabel}</span>
                <span className="mt-1.5 block h-1 w-full overflow-hidden rounded-full bg-[var(--app-accent-soft)]" aria-hidden="true">
                  <span
                    className="block h-full rounded-full bg-[var(--app-accent)]"
                    style={{ width: `${profileConfidenceRatio(averageConfidence) * 100}%` }}
                  />
                </span>
              </span>
            ) : (
              <span className="text-[12.5px] font-medium text-[var(--app-surface-text-muted)]">—</span>
            )}
          </ProfileStat>
        </dl>
      </div>
    </section>
  )
}

function ProfileStat({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0 px-5 py-0 first:pl-0 last:pr-0 max-[560.01px]:px-0 max-[560.01px]:py-2">
      <dt className="m-0 text-[12px] leading-[1.5] text-[var(--app-surface-text-muted)]">{label}</dt>
      <dd className="m-0 mt-0.5 text-[12.5px] font-medium text-[var(--app-surface-text)]">{children}</dd>
    </div>
  )
}

function RepositoryCard({ repository, error }: {
  repository: RepositoryProfileRepository
  error?: string
}) {
  const role = repositoryRoleMeta(repository.role)
  const path = repository.pathWithNamespace || repository.repositoryId

  return (
    <article className="overflow-hidden rounded-xl border border-[var(--app-surface-border)] bg-[var(--app-surface)]">
      <div className="flex flex-wrap items-start gap-3 px-[18px] py-4 max-[720.01px]:px-3.5">
        <span
          className="inline-grid h-[38px] w-[38px] flex-none place-items-center rounded-[10px] border border-[var(--app-accent-border)] bg-[var(--app-accent-soft)] text-[19px] text-[var(--app-accent)]"
          aria-hidden="true"
        >
          <BranchesOutlined />
        </span>
        <div className="flex-1 min-w-0">
          <div className="flex flex-wrap items-center gap-y-1 gap-x-2">
            <h3 className="m-0 text-[15px] font-semibold leading-[1.45] tracking-[0.005em] text-[var(--app-surface-text)] [overflow-wrap:anywhere]">
              {path}
            </h3>
            <span className={`tp-tone-tag tone-${role.tone}`} title={`仓库角色：${role.label}`}>{role.label}</span>
          </div>
          <p className="mt-0.5 text-[11.5px] text-[var(--app-surface-text-muted)]">GitLab · {repository.repositoryId}</p>
        </div>
        <div className="flex flex-none items-center gap-1.5 max-[560.01px]:w-full max-[560.01px]:justify-between max-[560.01px]:pl-[50px]">
          <div className="flex flex-none items-center gap-2" title="模型对仓库角色判断的置信度">
            <ConfidenceRing value={repository.confidence} />
            <span className="w-[56px] text-[11px] leading-[1.5] text-[var(--app-surface-text-muted)]">识别<br />置信度</span>
          </div>
          <Tooltip title="复制仓库路径">
            <button
              type="button"
              className="inline-grid h-7 w-7 cursor-pointer place-items-center rounded-md border-0 bg-transparent p-0 text-[var(--app-surface-text-muted)] hover:bg-[var(--app-surface-hover)] hover:text-[var(--app-accent)]"
              aria-label={`复制仓库路径 ${path}`}
              onClick={() => void copyText(path, { success: '已复制仓库路径' })}
            >
              <CopyOutlined aria-hidden />
            </button>
          </Tooltip>
        </div>
      </div>
      {error ? (
        <div
          className="flex items-start gap-2 border-t border-[var(--app-review-warning-border)] bg-[var(--app-status-warning-bg)] px-[18px] py-2 text-[11.5px] leading-[1.7] text-[var(--app-status-warning-text)]"
          role="status"
        >
          <WarningOutlined className="mt-0.5 shrink-0" aria-hidden />
          <span><strong className="font-semibold">仓库读取失败</strong>：{error}</span>
        </div>
      ) : null}
      <div className="grid grid-cols-1 border-t border-[var(--app-surface-divider)] min-[1001px]:grid-cols-[minmax(0,1fr)_312px]">
        <div className="px-[18px] py-4 max-[720.01px]:px-3.5">
          <FieldLabel>职责</FieldLabel>
          <p className="m-0 mt-1.5 text-balance text-[13.5px] leading-[1.85] text-[var(--app-surface-text)] [overflow-wrap:anywhere]">
            {repository.responsibilitySummary || '画像未记录职责摘要'}
          </p>
          <div className="mt-4 grid grid-cols-2 gap-[18px] max-[560.01px]:grid-cols-1 max-[560.01px]:gap-3.5">
            <div>
              <FieldLabel>技术栈</FieldLabel>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {repository.techStack.length
                  ? repository.techStack.map((item, index) => <Chip key={`${item}-${index}`}>{item}</Chip>)
                  : <span className="text-[11.5px] text-[var(--app-surface-text-muted)]">未识别</span>}
              </div>
            </div>
            <div>
              <FieldLabel>关键目录</FieldLabel>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {repository.keyPaths.length
                  ? repository.keyPaths.map((item, index) => <Chip key={`${item}-${index}`} mono>{item}</Chip>)
                  : <span className="text-[11.5px] text-[var(--app-surface-text-muted)]">未识别</span>}
              </div>
            </div>
          </div>
        </div>
        <div className="border-t border-[var(--app-surface-divider)] px-[18px] py-4 min-[1001px]:border-l min-[1001px]:border-t-0 max-[720.01px]:px-3.5">
          <div className="flex items-center gap-x-2">
            <FieldLabel>判断证据</FieldLabel>
            <span className="text-[11.5px] tabular-nums text-[var(--app-surface-text-muted)]">{repository.evidence.length} 条</span>
          </div>
          {repository.evidence.length ? (
            <>
              <ul className="m-0 mt-1.5 list-none p-0">
                {repository.evidence.map((item, index) => <EvidenceItem key={`${item}-${index}`} item={item} />)}
              </ul>
              <p className="m-0 mt-2 text-[11px] leading-[1.6] text-[var(--app-surface-text-muted)]">证据用于支持角色判定。</p>
            </>
          ) : (
            <p className="m-0 mt-1.5 text-[11.5px] text-[var(--app-surface-text-muted)]">无</p>
          )}
        </div>
      </div>
    </article>
  )
}

function ConfidenceRing({ value }: { value: number }) {
  const ratio = profileConfidenceRatio(value)
  const label = formatProfileConfidence(value)
  return (
    <span className="relative inline-grid h-11 w-11 flex-none place-items-center" role="img" aria-label={`识别置信度 ${label}`}>
      <svg className="absolute inset-0" width="44" height="44" viewBox="0 0 44 44" aria-hidden="true">
        <g transform="rotate(-90 22 22)">
          <circle cx="22" cy="22" r="18" fill="none" stroke="var(--app-accent-soft)" strokeWidth="3.5" />
          <circle
            className={styles.ringProgress}
            cx="22"
            cy="22"
            r="18"
            fill="none"
            stroke="var(--app-accent)"
            strokeWidth="3.5"
            strokeLinecap="round"
            strokeDasharray={RING_CIRCUMFERENCE}
            strokeDashoffset={RING_CIRCUMFERENCE * (1 - ratio)}
          />
        </g>
      </svg>
      <span className="text-[11px] font-semibold tabular-nums text-[var(--app-surface-text)]">{label}</span>
    </span>
  )
}

function FieldLabel({ children }: { children: ReactNode }) {
  return (
    <h4 className="m-0 text-[11px] font-semibold leading-[1.5] tracking-[0.08em] text-[var(--app-surface-text-muted)]">
      {children}
    </h4>
  )
}

function Chip({ children, mono = false }: { children: ReactNode; mono?: boolean }) {
  return (
    <span className={cx(
      'inline-flex min-h-[22px] items-center rounded-md border border-[var(--app-surface-border)] bg-[var(--app-surface-hover)] px-2 py-0.5 text-[11.5px] leading-[18px] text-[var(--app-surface-chip-text)]',
      mono && 'font-mono text-[var(--app-surface-accent-strong)]',
    )}>
      {children}
    </span>
  )
}

function EvidenceItem({ item }: { item: string }) {
  const isFolder = item.endsWith('/') || !/\.[A-Za-z0-9]+$/.test(item)
  return (
    <li className="flex min-h-[29px] items-center gap-2 font-mono text-[11.5px] text-[var(--app-surface-chip-text)] [overflow-wrap:anywhere]">
      {isFolder
        ? <FolderOutlined className="flex-none text-[var(--app-surface-text-muted)]" aria-hidden />
        : <FileOutlined className="flex-none text-[var(--app-surface-text-muted)]" aria-hidden />}
      {item}
    </li>
  )
}

function EmptyRepositoryProfile() {
  return (
    <div className="mx-auto flex min-h-[220px] w-full max-w-[1160px] items-center justify-center rounded-xl border border-[var(--app-surface-border)] bg-[var(--app-surface)]">
      <Empty description="暂无仓库画像" image={Empty.PRESENTED_IMAGE_SIMPLE} />
    </div>
  )
}
