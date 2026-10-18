// The Vite development server proxies /api to the backend in local and Compose runs.
const apiBase = (import.meta.env.VITE_API_BASE_URL || '/api/v1').replace(
  /\/$/,
  '',
)

// Fixed UUID from backend/scripts/seed.py (restaurant:demo); synthetic data only.
export const restaurantId =
  import.meta.env.VITE_RESTAURANT_ID || 'c8fc168c-b516-5055-8a32-7ab06d0332f6'

export interface ApiMoney {
  amount: string
  currency: 'USD' | 'LBP'
}

export interface ApiMenu {
  restaurant_id: string
  currency: 'USD' | 'LBP'
  categories: { id: string; name: string; sort_order: number }[]
  items: {
    id: string
    category_id: string
    sort_order: number
    name: string
    description: string | null
    price: ApiMoney
    available: boolean
    allergens: string[]
  }[]
}

export interface ApiOrder {
  id: string
  restaurant_id: string
  display_number: string
  channel: 'dine_in' | 'takeaway'
  table_label: string | null
  lines: {
    id: string
    menu_item_id: string
    name: string
    quantity: number
    notes: string | null
    unit_price: ApiMoney
    line_total: ApiMoney
    status: 'queued' | 'preparing' | 'ready' | 'served'
  }[]
  total: ApiMoney
  created_at: string
}

export interface OrderBody {
  channel: 'dine_in' | 'takeaway'
  table_label?: string
  lines: { menu_item_id: string; quantity: number; notes?: string }[]
}

export class ApiFailure extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly details: {
      location: (string | number)[]
      message: string
    }[] = [],
  ) {
    super(message)
  }
}

async function readResponse<T>(response: Response): Promise<T> {
  const body: unknown = await response.json().catch(() => null)
  if (!response.ok) {
    const error = body as {
      code?: string
      message?: string
      details?: { location: (string | number)[]; message: string }[]
    } | null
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
  return readResponse<ApiMenu>(await fetch(restaurantUrl('/menu'), { signal }))
}

export async function postOrder(
  body: OrderBody,
  idempotencyKey: string,
): Promise<ApiOrder> {
  return readResponse<ApiOrder>(
    await fetch(restaurantUrl('/orders'), {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        'Idempotency-Key': idempotencyKey,
      },
      body: JSON.stringify(body),
    }),
  )
}
