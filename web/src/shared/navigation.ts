import { useSyncExternalStore } from 'react'

export type View = 'experiments' | 'repositories' | 'datasets' | 'builder'
type Selection = 'experiment' | 'repository' | 'dataset' | 'spec'

const SELECTIONS: Record<View, Selection> = {
  experiments: 'experiment',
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

export function useView(): [View, (view: View) => void] {
  const name = useSearch().get('view')
  const view = name === 'repositories' || name === 'datasets' || name === 'builder' ? name : 'experiments'
  function select(next: View): void {
    const url = new URL(window.location.href)
    url.searchParams.set('view', next)
    for (const [owner, param] of Object.entries(SELECTIONS)) {
      if (owner !== next) url.searchParams.delete(param)
    }
    update(url, false)
  }
  return [view, select]
}

export function useSelection(view: View): [string | null, (id: string | null) => void] {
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
