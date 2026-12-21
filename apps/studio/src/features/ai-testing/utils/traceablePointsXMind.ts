import JSZip from 'jszip'
import { randomId } from '@/shared/utils/crypto'
import { saveBlob } from '@/shared/utils/download'
import type { TraceableModule } from './traceablePointsModel'

type Topic = {
  id: string
  class: 'topic'
  title: string
  children?: { attached: Topic[] }
}

function topic(title: string, attached?: Topic[]): Topic {
  return { id: randomId(), class: 'topic', title, ...(attached ? { children: { attached } } : {}) }
}

export async function saveTraceablePointsXMind(modules: TraceableModule[], requirementName: string) {
  const title = requirementName.trim() || '需求'
  const branches = modules.map(module => topic(module.title, module.scenes.map(scene =>
    topic(scene.title, scene.points.map(point => topic(point.title, point.assertions.filter(item => !item.exclusionReason).map(item => topic(item.check))))),
  )))
  const sheet = { id: randomId(), class: 'sheet', title: '测试点', rootTopic: topic(title, branches) }

  // 使用 XMind 官方生成器的 JSON 归档结构，仅写入文本主题。
  const zip = new JSZip()
  zip.file('content.json', JSON.stringify([sheet]))
  zip.file('metadata.json', JSON.stringify({ creator: { name: 'MTX Studio' }, dataStructureVersion: '2' }))
  zip.file('manifest.json', JSON.stringify({ 'file-entries': { 'content.json': {}, 'metadata.json': {} } }))
  const bytes = await zip.generateAsync({ type: 'arraybuffer', compression: 'DEFLATE' })
  const fileStem = Array.from(title.replace(/[<>:"/\\|?*\s]/g, ' ').replace(/ +/g, ' ').trim()).slice(0, 58).join('') || '需求'
  saveBlob(new Blob([bytes], { type: 'application/vnd.xmind.workbook' }), `${fileStem}-测试点.xmind`)
}
