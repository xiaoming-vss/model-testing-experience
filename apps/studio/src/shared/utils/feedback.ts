import type { ArgsProps, JointContent, MessageInstance } from 'antd/es/message/interface'
import { bindFeedbackMessage, getFeedbackMessage } from './feedbackChannel'
import { notify } from './toast'

export { bindFeedbackMessage }

type ToastKind = 'success' | 'error' | 'warning' | 'info'

function isArgsProps(content: JointContent): content is ArgsProps {
  return typeof content === 'object' && content !== null && !('$$typeof' in content) && 'content' in content
}

function show(kind: ToastKind, content: JointContent, duration?: number | (() => void), onClose?: () => void) {
  const args = isArgsProps(content)
    ? content
    : { content, duration: typeof duration === 'number' ? duration : undefined, onClose: typeof duration === 'function' ? duration : onClose }
  const options = {
    duration: args.duration,
    key: args.key,
    onClose: args.onClose,
  }
  return kind === 'error'
    ? notify.error({ ...options, title: '操作未完成', description: args.content })
    : notify[kind]({ ...options, title: args.content })
}

/**
 * Legacy message API shared by feature code. Transient calls render through the
 * global notify toast; open/loading/destroy stay on the raw antd channel.
 */
export const message: MessageInstance = {
  info: (content, duration, onClose) => show('info', content, duration, onClose),
  success: (content, duration, onClose) => show('success', content, duration, onClose),
  error: (content, duration, onClose) => show('error', content, duration, onClose),
  warning: (content, duration, onClose) => show('warning', content, duration, onClose),
  loading: (...args) => getFeedbackMessage().loading(...args),
  open: (...args) => getFeedbackMessage().open(...args),
  destroy: (...args) => getFeedbackMessage().destroy(...args),
}
