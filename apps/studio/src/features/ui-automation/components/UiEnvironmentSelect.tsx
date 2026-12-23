import { Button, Select } from 'antd'
import { EnvironmentDrawer } from '@/domain/projects/components/EnvironmentDrawer'
import type { UiEnvironment } from '../hooks/useUiEnvironment'

export function UiEnvironmentSelect({ environment: env }: { environment: UiEnvironment }) {
  return <>
    <Select aria-label="UI 环境" className="w-[180px] max-w-full" placeholder="请选择 UI 环境" loading={env.environmentsQuery.isLoading}
      value={env.resolvedEnvironmentId || undefined} options={env.environmentOptions} onChange={env.setSelectedEnvironmentId} />
    <Button onClick={() => env.setEnvironmentDrawerOpen(true)}>环境管理</Button>
    <EnvironmentDrawer open={env.environmentDrawerOpen} projectId={env.projectId} kind="ui"
      currentEnvironmentId={env.resolvedEnvironmentId} onClose={() => env.setEnvironmentDrawerOpen(false)}
      onSelectEnvironment={id => env.setSelectedEnvironmentId(id ?? '')} />
  </>
}
