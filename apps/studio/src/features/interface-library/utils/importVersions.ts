import type { ImportItem } from '../types'

export function importVersions(selectedItems: ImportItem[]) {
  const expectedItems: Record<string, number> = {}
  selectedItems.forEach(item => {
    if (item.existingVersion !== null && item.existingVersion !== undefined) {
      expectedItems[item.key] = item.existingVersion
    }
  })
  return expectedItems
}
