import type { components } from './schema'
import { connectionFetch } from '../connectivity'

// The Vite development server proxies /api to the backend in local and Compose runs.
const apiBase = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(
  /\/$/,
  '',
)

// Fixed UUID from backend/scripts/seed.py (restaurant:demo); synthetic data only.
export const restaurantId =
  import.meta.env.VITE_RESTAURANT_ID || 'c8fc168c-b516-5055-8a32-7ab06d0332f6'

// Contract types are generated from docs/api/openapi.json into ./schema.d.ts
// (npm run api:types); CI fails if they drift (npm run api:check).
type Schemas = components['schemas']
export type ApiMoney = Schemas['Money']
export type ApiMenu = Schemas['Menu']
export type ApiOrder = Schemas['Order']
export type OrderBody =
  Schemas['DineInOrderCreate'] | Schemas['TakeawayOrderCreate']
export type ApiErrorDetail = Schemas['ErrorDetail']

export class ApiFailure extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly details: ApiErrorDetail[] = [],
  ) {
    super(message)
  }
}

async function readResponse<T>(response: Response): Promise<T> {
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const error = body as Partial<Schemas['ErrorResponse']> | null
    throw new ApiFailure(
      response.status,
      error?.code || 'request_failed',
      error?.message || `Request failed (${response.status}).`,
      error?.details || [],
    )
  }
  return body as T
}

function restaurantUrl(path: string): string {
  return `${apiBase}/restaurants/${restaurantId}${path}`
}

export async function getMenu(signal?: AbortSignal): Promise<ApiMenu> {
  return readResponse<ApiMenu>(
    await connectionFetch(restaurantUrl('/menu'), {
      signal,
      cache: 'no-store',
    }),
  )
}

// A guest's phone starts the menu request before React's first render, so it
// overlaps start-up on a slow connection (SCRUM-54). It is taken once; later
// loads and retries fetch afresh.
let earlyMenu: Promise<ApiMenu> | null = null

export function requestMenuEarly() {
  earlyMenu = getMenu()
  // Handled where it is taken; this only stops an "unhandled rejection" warning.
  earlyMenu.catch(() => {})
}

export function takeEarlyMenu(): Promise<ApiMenu> | null {
  const menu = earlyMenu
  earlyMenu = null
  return menu
}

export async function postOrder(
  body: OrderBody,
  idempotencyKey: string,
  queued = false,
): Promise<ApiOrder> {
  return readResponse<ApiOrder>(
    await connectionFetch(
      restaurantUrl('/orders'),
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Idempotency-Key': idempotencyKey,
        },
        body: JSON.stringify(body),
      },
      { guard: !queued },
    ),
  )
}
