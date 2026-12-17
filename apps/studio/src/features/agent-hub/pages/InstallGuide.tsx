import { useState } from 'react'
import { Alert, Button, Checkbox, Segmented, Spin, Typography } from 'antd'
import { useQuery } from '@tanstack/react-query'
import {
  agentDigestBoxClass,
  agentHeadingSmClass,
  agentInstallLayoutClass,
  agentRowWrapGap3Class,
  agentSectionHeadClass,
  agentSectionHeadTightClass,
  agentSectionSurfaceClass,
  agentStackMdClass,
} from '../components/agentHubClasses'

type Release = { platform: string; version: string; installerSha256: string; offlineSha256: string }

async function currentRelease(): Promise<Release> {
  const response = await fetch('/agent-dist/current.json', { cache: 'no-store', credentials: 'omit', redirect: 'error' })
  if (!response.ok) throw new Error('Release unavailable')
  const release = await response.json()
  const digest = /^[0-9a-f]{64}$/
  if (release.platform !== 'linux-amd64' || typeof release.version !== 'string' || !/^\d+\.\d+\.\d+$/.test(release.version)
    || !digest.test(release.installerSha256) || !digest.test(release.offlineSha256)) {
    throw new Error('Invalid release')
  }
  return release
}

function ReleaseDigestAside({ release }: { release: Release }) {
  return (
    <aside className="flex flex-col gap-3 xl:col-span-4">
      <div className={agentSectionSurfaceClass}>
        <div className={agentSectionHeadTightClass}>
          <h3 className={agentHeadingSmClass}>当前站点发行版</h3>
          <span className="tp-tone-tag tone-blue font-mono">v{release.version}</span>
        </div>
        <div className="mb-3 text-[12px] text-[var(--srf-text-secondary)]">
          目标平台：<span className="font-mono text-[var(--srf-text)]">Linux x86-64</span>
        </div>
        <Alert
          type="warning"
          showIcon
          className="mb-3"
          title="请独立核对 SHA-256"
          description="首次运行前请通过独立渠道向管理员核对摘要，不要仅凭本页提供的摘要信任安装器。"
        />
        <div className={agentStackMdClass}>
          <div>
            <div className="mb-1 text-[12px] font-medium text-[var(--srf-text-secondary)]">安装器 SHA-256</div>
            <div className={agentDigestBoxClass}>{release.installerSha256}</div>
          </div>
          <div>
            <div className="mb-1 text-[12px] font-medium text-[var(--srf-text-secondary)]">离线包 SHA-256</div>
            <div className={agentDigestBoxClass}>{release.offlineSha256}</div>
          </div>
        </div>
      </div>
    </aside>
  )
}

export function InstallGuide({ generation = false, platform = false, external = false, review = false, createSprint = false, createRequirement = false }: {
  createSprint?: boolean
  createRequirement?: boolean
  review?: boolean
  generation?: boolean
  platform?: boolean
  external?: boolean
}) {
  const [installMode, setInstallMode] = useState<'intranet' | 'offline'>('intranet')
  const [targetAgent, setTargetAgent] = useState<'codex' | 'claude-code' | 'zcode'>('codex')
  const [withGeneration, setWithGeneration] = useState(generation)
  const [withPlatform, setWithPlatform] = useState(false)
  const [withExternal, setWithExternal] = useState(false)
  const [withSprint, setWithSprint] = useState(false)
  const [withRequirement, setWithRequirement] = useState(false)
  const [withReview, setWithReview] = useState(false)

  const { data, isPending, isError, refetch } = useQuery({
    queryKey: ['mtx-current-release'],
    queryFn: currentRelease,
    retry: false,
  })

  if (isPending) return <div className="grid min-h-[220px] place-items-center"><Spin aria-label="读取安装包" /></div>
  if (isError || !data) {
    return (
      <Alert
        type="warning"
        showIcon
        title="当前站点尚无可用安装包"
        description="请联系平台维护者核对私有发行目录。"
        action={<Button onClick={() => refetch()}>重试</Button>}
      />
    )
  }

  const root = window.location.origin + '/agent-dist/' + data.version
  const installer = root + '/mtx-install'
  const offline = root + '/mtx-offline-linux-amd64.zip'
  const installCmd = installMode === 'intranet'
    ? `chmod +x mtx-install && ./mtx-install --url ${root}/mtx-linux-amd64.zip`
    : 'chmod +x mtx-install && ./mtx-install --bundle mtx-linux-amd64.zip'
  const [major, minor, patch] = data.version.split('.').map(Number)
  const supports = (min: number, fix = 0) => major > 0 || minor > min || (minor === min && patch >= fix)
  const showGraph = generation && supports(3)
  const showPlatform = platform && supports(4)
  const showExternal = external && supports(5)
  const showSprint = createSprint && supports(8)
  const showRequirement = createRequirement && supports(8)
  const showReview = review && supports(6)
  const agent = targetAgent === 'zcode' && !supports(7, 4) ? 'codex' : targetAgent
  const loginFlags = [
    showSprint && withSprint ? '--create-sprint' : '',
    showRequirement && withRequirement ? '--create-requirement' : '',
    showGraph && withGeneration ? '--generation' : '',
    showPlatform && withPlatform ? '--platform-ai' : '',
    showExternal && withExternal ? '--external' : '',
    showReview && withReview ? '--review' : '',
  ].filter(Boolean)
  const loginCmd = `~/.local/bin/mtx auth login --site ${window.location.origin} --profile work${loginFlags.length ? ' ' + loginFlags.join(' ') : ''}`
  const skill = supports(7) && loginFlags.length ? ' --name mtx-workflow'
    : showReview && withReview ? ' --name mtx-candidate-review' : ''
  const skillCmd = `~/.local/bin/mtx skill install --agent ${agent}${skill}`

  return (
    <div className={agentInstallLayoutClass}>
      <div className="flex flex-col gap-3.5 xl:col-span-8">
        <section className={agentSectionSurfaceClass}>
          <div className={agentSectionHeadClass}>
            <h3 className={agentHeadingSmClass}>1. 下载并安装 CLI</h3>
            <Segmented
              size="small"
              value={installMode}
              onChange={value => setInstallMode(value as 'intranet' | 'offline')}
              options={[{ value: 'intranet', label: '内网安装' }, { value: 'offline', label: '离线安装' }]}
            />
          </div>
          <p className="m-0 mb-3 text-[12.5px] leading-[19px] text-[var(--srf-text-secondary)]">
            {installMode === 'intranet'
              ? '在下载目录核对 sha256sum mtx-install 输出与右侧一致后运行以下命令，默认安装至 ~/.local/bin。'
              : '核对离线包摘要后解压，在解压目录运行以下命令。安装器会校验签名并自检，无需联网。'}
          </p>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <Button type="primary" href={installer} download="mtx-install">下载安装器</Button>
            <Button href={offline} download="mtx-offline-linux-amd64.zip">下载完整离线包</Button>
          </div>
          <Typography.Paragraph copyable code style={{ marginBottom: 0 }}>{installCmd}</Typography.Paragraph>
        </section>

        <section className={agentSectionSurfaceClass}>
          <div className={agentSectionHeadClass}>
            <h3 className={agentHeadingSmClass}>2. 连接本站并完成授权</h3>
            {(showGraph || showPlatform || showExternal || showReview || showSprint || showRequirement) ? (
              <div className={agentRowWrapGap3Class}>
                {showSprint ? <Checkbox checked={withSprint} onChange={e => setWithSprint(e.target.checked)}>创建迭代</Checkbox> : null}
                {showRequirement ? <Checkbox checked={withRequirement} onChange={e => setWithRequirement(e.target.checked)}>创建需求</Checkbox> : null}
                {showGraph ? <Checkbox checked={withGeneration} onChange={e => setWithGeneration(e.target.checked)}>生成图谱</Checkbox> : null}
                {showExternal ? <Checkbox checked={withExternal} onChange={e => setWithExternal(e.target.checked)}>外部生成</Checkbox> : null}
                {showReview ? <Checkbox checked={withReview} onChange={e => setWithReview(e.target.checked)}>候选自检</Checkbox> : null}
                {showPlatform ? <Checkbox checked={withPlatform} onChange={e => setWithPlatform(e.target.checked)}>平台 AI</Checkbox> : null}
              </div>
            ) : null}
          </div>
          <p className="m-0 mb-2.5 text-[12.5px] leading-[19px] text-[var(--srf-text-secondary)]">
            浏览器授权需要 Linux Secret Service 和 secret-tool。只在本人发起登录后于左侧「设备码审批」批准短码。
          </p>
          <Typography.Paragraph copyable code className="mb-2">{loginCmd}</Typography.Paragraph>
          <div className="flex flex-col gap-1 text-[12px] text-[var(--srf-text-secondary)]">
            {showReview ? <p className="m-0">记录问题和答复需勾选候选自检。提交修订还需外部生成权限。</p> : null}
            {showExternal ? <p className="m-0">0.5.0 起可追加 --external，授权本地 Agent 读取指定项目材料并提交功能链候选，不调用平台模型。</p> : null}
            {showPlatform ? <p className="m-0">0.4.0 起可追加 --platform-ai，分别选择发起和取消权限；仅查看进度需勾选生成图谱权限。</p> : null}
            {showGraph ? <p className="m-0">0.3.0 及以上查看生成图谱可追加 --generation；候选正文单独授权，旧授权不会自动扩大。</p> : null}
          </div>
        </section>

        <section className={agentSectionSurfaceClass}>
          <div className={agentSectionHeadClass}>
            <h3 className={agentHeadingSmClass}>3. 安装 Agent 内置技能</h3>
            <Segmented
              size="small"
              value={agent}
              onChange={value => setTargetAgent(value as typeof targetAgent)}
              options={[
                { value: 'codex', label: 'Codex' },
                { value: 'claude-code', label: 'Claude Code' },
                ...(supports(7, 4) ? [{ value: 'zcode', label: 'ZCode' }] : []),
              ]}
            />
          </div>
          <Typography.Paragraph copyable code className="mb-2">{skillCmd}</Typography.Paragraph>
          <p className="m-0 text-[12px] text-[var(--srf-text-secondary)]">
            {skill ? '升级前请备份旧技能。安装器会保留本地修改。' : '默认安装用例检索技能。'}自动化任务通过标准输入传入 PAT，不要将令牌写入命令参数或项目文件。
          </p>
        </section>
      </div>

      <ReleaseDigestAside release={data} />
    </div>
  )
}
