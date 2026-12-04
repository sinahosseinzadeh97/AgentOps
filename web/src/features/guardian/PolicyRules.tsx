import type { Policy } from './api'
import { DataTable } from '../../shared/layout'

function stringValue(value: unknown): string {
  return typeof value === 'string' ? value : ''
}

function stringArray(value: unknown): string[] {
  if (!Array.isArray(value)) return []
  return value.filter((item: unknown): item is string => typeof item === 'string')
}

function forbidden(rule: Policy['rules'][number]): string {
  for (const field of ['modules', 'calls', 'patterns']) {
    const values = stringArray(rule[field])
    if (values.length > 0) return `${field}: ${values.join(', ')}`
  }
  if (Array.isArray(rule.layers)) {
    return rule.layers.map((layer: unknown, index: number) => {
      const modules = typeof layer === 'string' ? layer : stringArray(layer).join(', ')
      return modules ? `${index + 1}: ${modules}` : ''
    }).filter(Boolean).join('\n')
  }
  return ''
}

export function PolicyRules({ rules }: { rules: Policy['rules'] }) {
  return (
    <DataTable headings={['Id', 'Kind', 'Paths', 'Forbids / layers (lowest first)', 'Reason']}>
      {rules.map((rule, index) => <tr key={index} className="border-t border-line">
        <th scope="row" className="py-2 pr-4 text-left font-mono text-[11px] font-normal">{stringValue(rule.id)}</th>
        <td className="py-2 pr-4">{stringValue(rule.kind)}</td>
        <td className="whitespace-pre-wrap py-2 pr-4 font-mono text-[11px]">{stringArray(rule.paths).join('\n')}</td>
        <td className="whitespace-pre-wrap py-2 pr-4 font-mono text-[11px]">{forbidden(rule)}</td>
        <td className="whitespace-pre-wrap py-2">{stringValue(rule.reason)}</td>
      </tr>)}
    </DataTable>
  )
}
