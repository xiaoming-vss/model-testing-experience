import { useLayoutEffect, useRef, useState } from 'react'

export function useGraphCanvas() {
  const canvasRef = useRef<HTMLDivElement | null>(null)
  const [canvasSize, setCanvasSize] = useState<{ width: number; height: number } | null>(null)

  useLayoutEffect(() => {
    const element = canvasRef.current
    if (!element) return
    const measure = () => {
      const width = element.clientWidth || Math.round(element.getBoundingClientRect().width) || 1200
      const height = element.clientHeight || Math.round(element.getBoundingClientRect().height) || 800
      setCanvasSize(current => current?.width === width && current.height === height ? current : { width, height })
    }
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const observer = new ResizeObserver(measure)
    observer.observe(element)
    return () => observer.disconnect()
  }, [])

  return { canvasRef, canvasSize }
}
