import type { ComponentProps } from 'react'
import styles from '../styles/flow-canvas-card.module.css'

export function FlowCanvasCard({ className, ...props }: ComponentProps<'div'>) {
  return <div {...props} className={`${styles.card} relative w-[180px] min-h-[86px] rounded-[8px] border border-(--srf-card-border) bg-(--srf-card) p-2.5 px-3 text-(--srf-text) ${className ?? ''}`} />
}
