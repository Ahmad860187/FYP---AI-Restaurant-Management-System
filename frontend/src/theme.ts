export type Theme = 'light' | 'dark' | 'system'
const key = 'mise-theme'
export function savedTheme(): Theme {
  try {
    const value = localStorage.getItem(key)
    if (value === 'light' || value === 'dark') return value
  } catch {
    /* Storage can be unavailable in private browsers. */
  }
  return 'system'
}
function applyTheme(theme: Theme) {
  const dark =
    theme === 'dark' ||
    (theme === 'system' &&
      window.matchMedia?.('(prefers-color-scheme: dark)').matches)
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
}
export function chooseTheme(theme: Theme) {
  try {
    localStorage.setItem(key, theme)
  } catch {
    /* Keep the current session usable. */
  }
  applyTheme(theme)
}
export function initializeTheme() {
  applyTheme(savedTheme())
  const media = window.matchMedia?.('(prefers-color-scheme: dark)')
  media?.addEventListener('change', () => applyTheme(savedTheme()))
  window.addEventListener('storage', (event) => {
    if (event.key === key || event.key === null) applyTheme(savedTheme())
  })
}
