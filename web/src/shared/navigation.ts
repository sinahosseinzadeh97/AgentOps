import { useSyncExternalStore } from 'react'

export type View = 'overview' | 'experiments' | 'compare' | 'optimization' | 'attempt' | 'failures' | 'guardian' | 'repositories' | 'datasets' | 'builder'
type SelectionView = Exclude<View, 'overview'>
type Selection = 'experiment' | 'runs' | 'session' | 'attempt' | 'label' | 'policy' | 'repository' | 'dataset' | 'spec'

const SELECTIONS: Record<SelectionView, Selection> = {
  experiments: 'experiment',
  compare: 'runs',
  optimization: 'session',
  attempt: 'attempt',
  failures: 'label',
  guardian: 'policy',
  repositories: 'repository',
  datasets: 'dataset',
  builder: 'spec',
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener('popstate', onChange)
  return () => window.removeEventListener('popstate', onChange)
}

function useSearch(): URLSearchParams {
  const search = useSyncExternalStore(subscribe, () => window.location.search)
  return new URLSearchParams(search)
}

function update(url: URL, replace: boolean): void {
  if (url.href === window.location.href) return
  if (replace) window.history.replaceState(null, '', url)
  else window.history.pushState(null, '', url)
  window.dispatchEvent(new PopStateEvent('popstate'))
}

function viewUrl(next: View): URL {
  const url = new URL(window.location.href)
  url.searchParams.set('view', next)
  for (const [owner, param] of Object.entries(SELECTIONS)) {
    if (owner !== next) url.searchParams.delete(param)
  }
  return url
}

export function useView(): [View, (view: View) => void] {
  const name = useSearch().get('view')
  const view = name === 'overview' || name === 'experiments' || name === 'compare' || name === 'optimization' || name === 'attempt' || name === 'failures' ||
    name === 'guardian' || name === 'repositories' || name === 'datasets' || name === 'builder' ? name : 'overview'
  return [view, (next) => update(viewUrl(next), false)]
}

function openSelection(view: SelectionView, id: string): void {
  const url = viewUrl(view)
  url.searchParams.set(SELECTIONS[view], id)
  update(url, false)
}

export const openAttempt = (id: string): void => openSelection('attempt', id)
export const openExperiment = (id: string): void => openSelection('experiments', id)
export const openFailures = (label: string): void => openSelection('failures', label)

export function useSelection(view: SelectionView): [string | null, (id: string | null) => void] {
  const param = SELECTIONS[view]
  const selected = useSearch().get(param)
  function select(id: string | null): void {
    const url = new URL(window.location.href)
    if (id) url.searchParams.set(param, id)
    else url.searchParams.delete(param)
    update(url, true)
  }
  return [selected, select]
}
