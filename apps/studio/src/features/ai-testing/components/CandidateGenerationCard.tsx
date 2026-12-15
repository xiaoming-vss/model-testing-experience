import { ThunderboltOutlined } from '@ant-design/icons'
import { Button } from 'antd'

type Props = {
  trialAvailable: boolean
  loading: boolean
  disabled: boolean
  run: () => void
}

export function CandidateGenerationCard({ trialAvailable, loading, disabled, run }: Props) {
  return <section className="gc-candidate-gen-card" aria-label="生成新版本">
    <div className="gc-candidate-gen-head">
      <span className="gc-candidate-gen-icon"><ThunderboltOutlined aria-hidden /></span>
      <div className="gc-candidate-gen-copy"><strong>生成新版本</strong><span>{trialAvailable ? '默认当前上游，也可直接改选候选' : '基于当前输入生成，已有内容会保留'}</span></div>
      <Button loading={loading} disabled={disabled} onClick={run}>开始生成</Button>
    </div>
  </section>
}
