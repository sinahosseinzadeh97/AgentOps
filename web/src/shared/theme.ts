// The colour theme: dark by default, light on request, remembered in this browser.
import { useSyncExternalStore } from 'react'

export type Theme = 'dark' | 'light'
const KEY = 'aes-theme'
const CHANGED = 'aes-theme-changed'

function read(): Theme {
  return document.documentElement.dataset.theme === 'light' ? 'light' : 'dark'
}

function apply(theme: Theme): void {
  if (theme === 'light') document.documentElement.dataset.theme = 'light'
  else delete document.documentElement.dataset.theme
}

/** Called once before the first render. Storage can be unavailable (private mode): then the default stays. */
export function applyStoredTheme(): void {
  try {
    apply(window.localStorage.getItem(KEY) === 'light' ? 'light' : 'dark')
  } catch {
    apply('dark')
  }
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGED, onChange)
  return () => window.removeEventListener(CHANGED, onChange)
}

export function useTheme(): [Theme, (theme: Theme) => void] {
  const theme = useSyncExternalStore(subscribe, read)
  function select(next: Theme): void {
    apply(next)
    try {
      window.localStorage.setItem(KEY, next)
    } catch {
      // not remembered, still applied
    }
    window.dispatchEvent(new Event(CHANGED))
  }
  return [theme, select]
}
