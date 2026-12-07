import { Component, type ReactNode, type RefObject } from 'react'
import { rebindApiCandidateCase, type ApiCandidateGroup } from '../../utils/apiCandidateReview'
import type { ApiConfigCaseView } from '../../utils/apiConfigDiagram'

type Props = {
  cases: ApiConfigCaseView[]
  groups: ApiCandidateGroup[]
  hasDetail: boolean
  listRef: RefObject<HTMLElement | null>
  panelRef: RefObject<HTMLDivElement | null>
  children: ReactNode
}

type Snapshot = { element: Element; row?: ApiConfigCaseView }

export class ApiCandidateRefreshFocus extends Component<Props> {
  // Read the focused row before React can reuse or remove its button.
  getSnapshotBeforeUpdate(previous: Props): Snapshot | null {
    const { groups, hasDetail, listRef, panelRef } = this.props
    const element = listRef.current?.ownerDocument.activeElement
    if (!element) return null
    if (previous.hasDetail && !hasDetail && panelRef.current?.contains(element)) return { element }
    if (groups === previous.groups || !listRef.current?.contains(element)) return null

    const key = element.getAttribute('data-api-case-key')
    const row = previous.cases.find((item) => item.key === key)
    return row ? { element, row } : null
  }

  componentDidUpdate(previous: Props, _state: unknown, snapshot: Snapshot | null) {
    const { cases, listRef } = this.props
    const list = listRef.current
    if (!snapshot || !list) return
    const { activeElement, body } = list.ownerDocument
    if (activeElement !== snapshot.element && activeElement !== body) return

    const row = snapshot.row && (previous.cases === cases ? snapshot.row : rebindApiCandidateCase(previous.cases, cases, snapshot.row))
    const button = row && Array.from(list.querySelectorAll<HTMLButtonElement>('[data-api-case-key]'))
      .find((item) => item.dataset.apiCaseKey === row.key)
    const target = button && !button.closest('[hidden]') ? button : list.parentElement?.querySelector('input')
    if (target !== activeElement) target?.focus()
  }

  render() {
    return this.props.children
  }
}
