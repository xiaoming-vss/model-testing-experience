import { isMap, visit, type Document } from 'yaml'

export function hasRecursiveCandidateAliases(document: Document) {
  let recursive = false
  visit(document, {
    Alias(_, alias, ancestors) {
      const target = alias.resolve(document)
      if (target && ancestors.includes(target)) {
        recursive = true
        return visit.BREAK
      }
    },
  })
  return recursive
}

/** Keep PyYAML scalar spelling and indentation by moving the selected source node, not its JS value. */
export function extractApiCandidateYaml(source: string, document: Document, node: unknown): string | null {
  if (!isMap(node) || !node.range || node.tag || node.anchor || document.directives?.yaml.explicit ||
    /^%TAG\b/m.test(source.slice(0, document.contents?.range?.[0]))) return null

  const [start, end] = node.range
  let selfContained = true
  visit(node, {
    Alias(_, alias) {
      const target = alias.resolve(document)?.range
      if (!target || target[0] < start || target[1] > end) selfContained = false
    },
  })
  if (!selfContained) return null

  const item = source.slice(start, end)
  if (node.flow) return `cases: [${item}]\n`

  const prefix = source.slice(source.lastIndexOf('\n', start - 1) + 1, start)
  if (prefix.length < 2 || !/^ *(- +)?$/.test(prefix)) return null
  // Keep the first key at its original column, including for explicit block scalar indentation.
  return `cases:\n${' '.repeat(prefix.length - 2)}- ${item}`
}
