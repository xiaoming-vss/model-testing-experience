import { Handle, Position } from '@xyflow/react'
import type { ReactNode } from 'react'
import { cx } from '@/shared/utils/cx'
import styles from '../styles/traceable-points.module.css'

type Props = {
  kind: 'root' | 'module' | 'scene'
  selected: boolean
  expanded?: boolean
  highlighted?: boolean
  label: string
  title: string
  onActivate: () => void
  children: ReactNode
}

export function CaseTreeNode({ kind, selected, expanded, highlighted, label, title, onActivate, children }: Props) {
  const className = kind === 'root'
    ? 'ai-case-name-tree-root'
    : `ai-case-name-tree-node ${kind === 'module' ? 'model' : 'test-model'}`
  return <>
    {kind !== 'root' ? <Handle type="target" position={Position.Left} className={styles.handle} /> : null}
    <div className={cx(styles.treeNodeWrap, selected && styles.treeNodeWrapSelected, highlighted && styles.treeNodeWrapRelated)}>
      <div
        className={cx(className, highlighted && 'is-related', 'cursor-pointer')}
        role="button"
        tabIndex={0}
        aria-pressed={selected}
        aria-expanded={expanded}
        aria-label={label}
        title={title}
        onClick={event => { event.stopPropagation(); onActivate() }}
        onKeyDown={event => {
          if (event.key !== 'Enter' && event.key !== ' ') return
          event.preventDefault()
          event.stopPropagation()
          onActivate()
        }}
      >
        {children}
      </div>
    </div>
    <Handle type="source" position={Position.Right} className={styles.handle} />
  </>
}
