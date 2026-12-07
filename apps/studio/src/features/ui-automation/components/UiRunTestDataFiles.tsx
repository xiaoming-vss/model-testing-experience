import type { UiRunTestDataFile } from '../types'

export function UiRunTestDataFiles({ files }: { files?: UiRunTestDataFile[] }) {
  if (!files?.length) return null

  return <div className="rounded-md bg-app-surface-muted p-2 text-xs text-app-surface-text">
    <div className="font-semibold">运行快照中的测试数据</div>
    <ul className="m-0 list-none p-0">
      {files.map(file => <li key={file.stepNumber} className="break-all">
        第 {file.stepNumber} 步 · {file.filename} · v{file.version}
      </li>)}
    </ul>
  </div>
}
