import { DownloadOutlined } from '@ant-design/icons'
import { Dropdown } from 'antd'
import { useState } from 'react'
import { ProjectActionButton } from '@/domain/projects/components/ProjectActionButton'
import { notify } from '@/shared/utils/toast'
import type { TraceableModule } from '../utils/traceablePointsModel'

type Props = {
  modules: TraceableModule[]
  requirementName: string
  onSaveImage: () => Promise<void> | undefined
}

const items = [
  { key: 'png', label: '保存图片（.png）' },
  { key: 'xmind', label: 'XMind（.xmind）' },
]

export function TraceablePointsExportMenu({ modules, requirementName, onSaveImage }: Props) {
  const [open, setOpen] = useState(false)
  const [exporting, setExporting] = useState(false)

  const exportFile = async (key: string) => {
    setOpen(false)
    if (exporting) return
    const isXMind = key === 'xmind'
    if (isXMind && !modules.length) {
      notify.warning('当前版本没有测试点可导出')
      return
    }
    setExporting(true)
    try {
      if (isXMind) {
        const { saveTraceablePointsXMind } = await import('../utils/traceablePointsXMind')
        await saveTraceablePointsXMind(modules, requirementName)
        notify.success('XMind 下载已开始')
      } else {
        const image = onSaveImage()
        if (image) {
          await image
          notify.success('图片已保存')
        }
      }
    } catch {
      notify.error(isXMind ? 'XMind 导出失败，请重试' : '图片导出失败，请重试')
    } finally {
      setExporting(false)
    }
  }

  return <Dropdown trigger={['click']} placement="bottomRight" autoFocus open={open} onOpenChange={setOpen} disabled={exporting}
    menu={{ items, onClick: ({ key }) => void exportFile(key) }}>
    <ProjectActionButton action="write" size="small" icon={<DownloadOutlined aria-hidden />} loading={exporting} aria-haspopup="menu" aria-expanded={open}>导出</ProjectActionButton>
  </Dropdown>
}
