import type { MessageInstance } from 'antd/es/message/interface'

let boundMessage: MessageInstance | null = null

export function bindFeedbackMessage(messageApi: MessageInstance) {
  boundMessage = messageApi
}

/** Raw antd message channel used by the shared toast renderer. */
export function getFeedbackMessage() {
  if (!boundMessage) {
    throw new Error('Feedback message API is not bound')
  }
  return boundMessage
}
