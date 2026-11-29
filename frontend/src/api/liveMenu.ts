import { getMenu } from './restaurant'
import type { ApiMenu } from './restaurant'

const REFRESH_MS = 25_000

export function watchMenu(
  onMenu: (menu: ApiMenu, initial: boolean) => void,
  onInitialFailure: (error: unknown) => void,
  preload?: Promise<ApiMenu> | null,
) {
  const controller = new AbortController()
  const { signal } = controller
  let pending = false

  async function load(initial = false) {
    if (signal.aborted || pending) return
    pending = true
    try {
      const menu = await (initial && preload ? preload : getMenu(signal))
      if (!signal.aborted) onMenu(menu, initial)
    } catch (error) {
      if (initial && !signal.aborted) onInitialFailure(error)
    } finally {
      pending = false
    }
  }

  function refresh() {
    if (document.visibilityState !== 'hidden') void load()
  }

  void load(true)
  const timer = window.setInterval(refresh, REFRESH_MS)
  window.addEventListener('focus', refresh)
  window.addEventListener('online', refresh)
  document.addEventListener('visibilitychange', refresh)
  return () => {
    controller.abort()
    window.clearInterval(timer)
    window.removeEventListener('focus', refresh)
    window.removeEventListener('online', refresh)
    document.removeEventListener('visibilitychange', refresh)
  }
}
