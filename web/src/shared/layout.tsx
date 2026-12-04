import type { ReactNode } from 'react'
import type { UseQueryResult } from '@tanstack/react-query'
import { errorMessage } from './api'
import { Notice } from './ui'

type FeatureLayoutProps = { title: string; action?: ReactNode; list: ReactNode; children: ReactNode }

export function FeatureLayout({ title, action, list, children }: FeatureLayoutProps) {
  return (
    <div className="grid h-full grid-cols-[300px_minmax(0,1fr)]">
      <aside className="flex min-h-0 flex-col border-r border-line bg-panel">
        <div className="flex items-center justify-between px-4 py-3">
          <h1 className="font-medium">{title}</h1>
          {action}
        </div>
        <nav aria-label={title} className="relative min-h-0 flex-1 overflow-y-auto">
          {list}
        </nav>
      </aside>
      <main className="relative min-h-0 overflow-y-auto">{children}</main>
    </div>
  )
}

type QueryContentProps<T> = {
  query: UseQueryResult<T, Error>
  children: (data: T) => ReactNode
  placement?: 'list' | 'detail'
  loading?: string
}

export function QueryContent<T>({ query, children, placement = 'detail', loading = 'Loading…' }: QueryContentProps<T>) {
  const spacing = placement === 'list' ? 'px-4 py-2' : 'px-8 py-6'
  if (query.isPending) return <p className={`${spacing} text-muted`}>{loading}</p>
  if (query.isError)
    return (
      <div className={spacing}>
        <Notice tone="error">{errorMessage(query.error)}</Notice>
      </div>
    )
  return children(query.data)
}

type ListItemProps = { selected: boolean; onSelect: () => void; children: ReactNode }

export function ListItem({ selected, onSelect, children }: ListItemProps) {
  return (
    <li>
      <button
        type="button"
        aria-current={selected ? 'true' : undefined}
        onClick={onSelect}
        className={`flex w-full items-center justify-between gap-3 border-l-2 px-4 py-2 text-left transition-colors duration-150 hover:bg-raised ${selected ? 'border-accent bg-raised' : 'border-transparent'}`}
      >
        {children}
      </button>
    </li>
  )
}

type EmptyDetailProps = { title: string; children: ReactNode }

export function EmptyDetail({ title, children }: EmptyDetailProps) {
  return (
    <section className="max-w-xl px-8 py-6">
      <h2 className="text-[22px] font-semibold tracking-tight">{title}</h2>
      <p className="mt-2 text-muted">{children}</p>
    </section>
  )
}

type SectionProps = { title: string; children: ReactNode; level?: 2 | 3 }

export function Section({ title, children, level = 3 }: SectionProps) {
  const Heading = level === 2 ? 'h2' : 'h3'
  return (
    <section aria-label={title}>
      <Heading className="mb-2 text-[13px] font-medium text-muted">{title}</Heading>
      {children}
    </section>
  )
}

type DataTableProps = { headings: string[]; children: ReactNode }

export function DataTable({ headings, children }: DataTableProps) {
  return (
    <div className="relative overflow-x-auto">
      <table className="w-full border-b border-line">
        <thead>
          <tr className="text-left text-[12px] text-dim">
            {headings.map((heading) => (
              <th key={heading} scope="col" className="pb-1.5 pr-4 font-normal">
                {heading}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </div>
  )
}

type TextListProps = { items: string[]; empty: string }

export function TextList({ items, empty }: TextListProps) {
  if (items.length === 0) return <p className="text-muted">{empty}</p>
  return (
    <ul className="font-mono text-[12px] text-muted">
      {items.map((item, index) => (
        <li key={`${index}-${item}`} className="break-all">
          {item}
        </li>
      ))}
    </ul>
  )
}
