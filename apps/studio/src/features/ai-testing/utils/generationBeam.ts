/**
 * 生成全景的运行光束：按真实路径长度以 320px/s 连续推进，
 * 光束头部到达下游卡片时触发一次命中反馈。
 *
 * 所有边共用一个 rAF 循环；画布不可见、阅读态或系统减少动态效果时冻结计时，
 * 与画布上其它动画的暂停语义一致。
 */

const BEAM_SPEED = 320
const BEAM_PERIOD = 1000
const HIT_DURATION = 700

type BeamOptions = {
  frame: HTMLElement | null
  distance: number
  tick: (shift: number) => void
  onArrive: () => void
}

type BeamSubscription = BeamOptions & { elapsed: number; fired: number }

const subscriptions = new Set<BeamSubscription>()
const hitTimers = new Map<string, number>()
let frameId = 0
let lastFrame = 0

const reduceMotion = typeof window !== 'undefined' && typeof window.matchMedia === 'function'
  ? window.matchMedia('(prefers-reduced-motion: reduce)')
  : null

function isVisible(subscription: BeamSubscription) {
  const frame = subscription.frame
  if (!frame?.isConnected || document.hidden) return false
  if (frame.dataset.flowVisible !== 'true') return false
  return frame.closest('.gc-canvas-stage.is-reading') === null
}

function step(now: number) {
  if (!subscriptions.size) {
    frameId = 0
    lastFrame = 0
    return
  }
  const delta = lastFrame ? Math.min(120, now - lastFrame) : 0
  lastFrame = now
  const animate = !reduceMotion?.matches
  for (const subscription of subscriptions) {
    if (!animate || !isVisible(subscription)) continue
    subscription.elapsed += delta
    subscription.tick((subscription.elapsed * BEAM_SPEED / 1000) % 320)
    // 第一束到达需要 distance / 320 秒，之后每隔 1 秒有一束到达。
    const delay = subscription.distance / BEAM_SPEED * 1000
    const arrived = subscription.elapsed >= delay
      ? Math.floor((subscription.elapsed - delay) / BEAM_PERIOD) + 1
      : 0
    if (arrived > subscription.fired) {
      subscription.fired = arrived
      subscription.onArrive()
    }
  }
  frameId = requestAnimationFrame(step)
}

function ensureLoop() {
  if (frameId || typeof requestAnimationFrame !== 'function') return
  lastFrame = 0
  frameId = requestAnimationFrame(step)
}

export function subscribeBeam(options: BeamOptions) {
  if (typeof requestAnimationFrame !== 'function') return () => undefined
  const subscription: BeamSubscription = { ...options, elapsed: 0, fired: 0 }
  subscriptions.add(subscription)
  options.tick(0)
  ensureLoop()
  return () => {
    subscriptions.delete(subscription)
    if (!subscriptions.size) {
      cancelAnimationFrame(frameId)
      frameId = 0
      lastFrame = 0
    }
  }
}

/** 给命中的阶段卡片加一次性反馈；同一卡片被多条边连续命中时重新计时。 */
export function pulseGenerationNode(nodeId: string, scope: ParentNode = document) {
  if (reduceMotion?.matches) return
  const node = Array.from(scope.querySelectorAll<HTMLElement>('.react-flow__node'))
    .find(element => element.dataset.id === nodeId)
  const stage = node?.querySelector<HTMLElement>('.gc-flow-stage')
  if (!stage) return
  stage.classList.remove('is-beam-hit')
  void stage.offsetWidth
  stage.classList.add('is-beam-hit')
  const previous = hitTimers.get(nodeId)
  if (previous) window.clearTimeout(previous)
  hitTimers.set(nodeId, window.setTimeout(() => {
    stage.classList.remove('is-beam-hit')
    hitTimers.delete(nodeId)
  }, HIT_DURATION))
}
