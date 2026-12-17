import { useState } from 'react'
import { Button, Collapse, Input } from 'antd'
import { CopyOutlined, RightOutlined } from '@ant-design/icons'
import { Link } from 'react-router-dom'
import { ListSurface } from '@/shared/components/ListSurface'
import { copyText } from '@/shared/utils/value'
import {
  agentHeadingSmClass,
  agentInstallLayoutClass,
  agentRowWrapGap2Class,
  agentSecondaryTextClass,
  agentSectionHeadClass,
  agentSectionSurfaceClass,
  agentToolbarLeftClass,
  agentToolbarRightClass,
} from '../components/agentHubClasses'
import type { AgentHubSection } from '../components/agentHubMeta'

function examples(project: string, requirement: string) {
  const target = `「${project}」项目下的「${requirement}」需求`
  return [
    ['查看需求', '只读', `列出「${project}」项目的迭代和各迭代的需求，附上编号。只查询，不做修改。`],
    ['创建迭代和需求', '0.8.0 起 · 需写权限', `请在「${project}」项目中创建迭代，再在该迭代下创建「${requirement}」需求。先向我确认迭代名称、起止时间和需求正文。每一步先展示预览，等我确认再创建，遇到同名记录不要重复创建。`],
    ['核对用例覆盖', '只读', `帮我查一下${target}有哪些有效的功能用例。请对照需求和用例步骤，列出已覆盖和待核实的场景。`],
    ['生成测试点', '外部生成', `用当前 Agent 为${target}生成测试点，复用已采用的范围分析。提交候选并自检，有关键疑问先问我，到测试点就停。`],
    ['生成完整功能用例', '外部生成', `请用当前 Agent 为${target}生成功能测试用例。复用已采用内容，每阶段提交候选并记录自检。依据明确时最多优化三轮，关键问题问我，等待我在平台采用。`],
    ['调用平台模型', '消耗项目额度', `请用平台模型为${target}生成测试点。先告诉我可用的模型连接和要执行的阶段，等我确认后再调用。`],
    ['审核与优化', '自检', `检查${target}的完整用例候选。若有多个版本先让我选。记录自检，依据明确时提交修订，遇到关键问题先问我。`],
    ['接着上次做', '恢复', `我已在平台采用${target}的测试点。按上次回执核对实际版本，沿用原授权范围，继续生成完整功能用例。`],
  ]
}

export function UsageGuide({ onSelect }: { onSelect: (section: AgentHubSection) => void }) {
  const [project, setProject] = useState('')
  const [requirement, setRequirement] = useState('')
  const prompts = examples(project.trim() || '商城', requirement.trim() || '订单保存')
  return (
    <ListSurface
      ariaLabelledBy="agent-usage-title"
      toolbar={(
        <div className="tp-list-toolbar">
          <div className={agentToolbarLeftClass}>
            <h2 id="agent-usage-title" className="tp-list-title">如何使用 MTX</h2>
          </div>
          <div className={agentToolbarRightClass}>
            <Button type="link" onClick={() => onSelect('install')}>安装指南<RightOutlined /></Button>
          </div>
        </div>
      )}
    >
      <div className={agentInstallLayoutClass}>
        <div className="flex min-w-0 flex-col gap-4 xl:col-span-8">
          <section className={agentSectionSurfaceClass}>
            <h3 className={agentHeadingSmClass}>复制示例，发给你的 Agent</h3>
            <p className="my-2 text-[13px] text-[var(--srf-text-secondary)]">
              填写名称或编号即可替换下方示例。留空时使用虚构的商城项目。复制不会发送消息或执行操作。
            </p>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <Input aria-label="项目名称或编号" placeholder="项目名称或编号，例如商城" allowClear value={project} onChange={e => setProject(e.target.value)} />
              <Input aria-label="需求名称或编号" placeholder="需求名称或编号，例如订单保存" allowClear value={requirement} onChange={e => setRequirement(e.target.value)} />
            </div>
          </section>
          <div className="divide-y divide-[var(--srf-divider)]">
            {prompts.map(([title, mode, prompt]) => (
              <section key={title} className="px-1 py-3 first:pt-0">
                <div className={agentSectionHeadClass}>
                  <div className={agentRowWrapGap2Class}>
                    <h3 className={agentHeadingSmClass}>{title}</h3>
                    <span className={agentSecondaryTextClass}>{mode}</span>
                  </div>
                  <Button size="small" icon={<CopyOutlined />} aria-label={`复制${title}示例`} onClick={() => void copyText(prompt)}>复制</Button>
                </div>
                <p className="m-0 select-text text-[13px] leading-6 wrap-anywhere">{prompt}</p>
              </section>
            ))}
          </div>
        </div>
        <aside className="flex min-w-0 flex-col gap-4 text-[13px] leading-6 xl:col-span-4">
          <section className={agentSectionSurfaceClass}>
            <h3 className={agentHeadingSmClass}>第一次使用</h3>
            <ol className="mt-2 mb-0 list-decimal space-y-2 pl-5">
              <li>安装 CLI 和工作流技能，在 Codex、Claude Code 或 ZCode 中开启新会话。</li>
              <li>告诉 Agent 可信站点和登录身份，在浏览器核对设备码，按项目勾选所需权限。不要粘贴令牌。</li>
              <li>先试只读查询。若 Agent 没有识别任务，可明确说“请使用 MTX”，或指定 mtx-workflow。</li>
            </ol>
            <Button type="link" className="mt-2" onClick={() => onSelect('grants')}>查看本人授权</Button>
          </section>
          <section className={agentSectionSurfaceClass}>
            <h3 className={agentHeadingSmClass}>选择生成方式</h3>
            <p className="my-2"><strong>外部生成</strong>会把获准材料交给当前 Agent。平台无法控制外部模型的数据流向。自检需另授权，完整用例还需用例读取权。</p>
            <p className="my-0"><strong>平台生成</strong>使用你选择的模型连接，消耗项目额度。发起与取消分别授权，只能取消同一授权发起的任务。</p>
          </section>
          <Collapse size="small" items={[
            { key: 'create', label: '能创建迭代和需求吗？', children: (
              <div>CLI 和服务端均支持 0.8.0 创建能力时，需分别授权创建迭代和创建需求。均需项目写权限，使用前先预览。也可以在网页<Link to="/projects">迭代与需求</Link>中创建迭代并直接添加需求。</div>
            ) },
            { key: 'adoption', label: '候选会自动入库吗？', children: '不会。先在平台核对并采用候选。完整用例还需要审核、预览并确认导入，才会进入正式用例库。' },
            { key: 'resume', label: '授权过期或任务中断怎么办？', children: '授权过期时通过安装指南重新登录并批准。恢复时提供原目标和回执，先核实实际进度。写入结果不明时不要换编号重发。' },
          ]} />
        </aside>
      </div>
    </ListSurface>
  )
}
