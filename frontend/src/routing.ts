// Hash routes keep the PWA working from any static host and from a printed QR code.
export const subscribeRoute = (callback: () => void) => {
  window.addEventListener('hashchange', callback)
  return () => window.removeEventListener('hashchange', callback)
}
export const getRoute = () => window.location.hash.slice(1) || '/menu'

/** Longest table label the order API accepts (contract: 1 to 20 characters). */
const MAX_TABLE_LABEL = 20

/**
 * The table in a guest QR link, `#/table/<label>` (SCRUM-54), or null for any other
 * route. The label is shown as text only; it is never trusted for authority.
 */
export function tableFromRoute(route: string): string | null {
  const match = /^\/table\/([^/?#]*)$/.exec(route)
  if (!match) return null
  let label = match[1]
  try {
    label = decodeURIComponent(label)
  } catch {
    // A malformed escape is shown as written rather than rejected.
  }
  return label.trim().slice(0, MAX_TABLE_LABEL)
}
