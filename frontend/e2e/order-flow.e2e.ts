import { expect, test } from '@playwright/test'
import type { APIRequestContext } from '@playwright/test'
import type { components } from '../src/api/schema'

type Order = components['schemas']['Order']
type Station = components['schemas']['Station']
type StationQueue = components['schemas']['StationQueue']

// Synthetic dishes from backend/scripts/seed.py, routed to two different stations.
const HUMMUS = 'Hummus & warm pita' // Cold mezze, USD 6.50, Sesame + Wheat
const CHICKEN = 'Lemon herb chicken' // Grill, USD 16.50
const SOLD_OUT = 'Pistachio cloud'
const NOTE = 'No onions'
const TABLE = 'E2E'

async function getJson<T>(
  request: APIRequestContext,
  path: string,
): Promise<T> {
  const response = await request.get(path)
  expect(response.ok(), `GET ${path} returned ${response.status()}`).toBe(true)
  return (await response.json()) as T
}

test('a dine-in order placed from the menu reaches the kitchen stations', async ({
  page,
  request,
}) => {
  await test.step('the seeded menu loads with prices', async () => {
    await page.goto('/#/menu')
    const hummusCard = page
      .getByRole('article')
      .filter({ has: page.getByRole('heading', { name: HUMMUS }) })
    await expect(hummusCard).toContainText('USD 6.50')
    await expect(hummusCard).toContainText('Contains: Sesame, Wheat')
    await expect(
      page.getByRole('button', { name: `Add ${SOLD_OUT}`, exact: true }),
    ).toBeDisabled()
  })

  await test.step('two dishes, a line note and a table', async () => {
    await page
      .getByRole('button', { name: `Add ${HUMMUS}`, exact: true })
      .click()
    await page
      .getByRole('button', { name: `Add ${CHICKEN}`, exact: true })
      .click()
    await page
      .getByRole('textbox', {
        name: `Kitchen note for ${CHICKEN}`,
        exact: true,
      })
      .fill(NOTE)
    await page.getByRole('button', { name: 'Dine in', exact: true }).click()
    await page.getByRole('textbox', { name: 'Table', exact: true }).fill(TABLE)
    await page.getByRole('button', { name: 'Review order' }).click()
  })

  const order =
    await test.step('review shows both lines, then place the order', async () => {
      const review = page.getByRole('dialog', {
        name: 'Review order',
        exact: true,
      })
      const reviewLine = (name: string) =>
        review.getByRole('listitem').filter({ hasText: name })
      await expect(review).toContainText('Dine in')
      await expect(review).toContainText(`Table ${TABLE}`)
      await expect(reviewLine(HUMMUS)).toContainText('1 \u00d7')
      await expect(reviewLine(CHICKEN)).toContainText(NOTE)
      const placed = page.waitForResponse(
        (response) =>
          response.request().method() === 'POST' &&
          new URL(response.url()).pathname.endsWith('/orders'),
      )
      await review.getByRole('button', { name: 'Place order' }).click()
      const response = await placed
      expect(response.status()).toBe(201)
      return (await response.json()) as Order
    })

  await test.step('the receipt shows the saved order number and total', async () => {
    // The test never computes money: it shows what the server returned.
    const receipt = page
      .getByRole('status')
      .filter({ hasText: `Order #${order.display_number} saved` })
    await expect(receipt).toContainText('2 items')
    await expect(receipt).toContainText(
      `${order.total.currency} ${order.total.amount}`,
    )
    expect(order.channel).toBe('dine_in')
    expect(order.table_label).toBe(TABLE)
    expect(
      order.lines.map(({ name, quantity, notes, status }) => ({
        name,
        quantity,
        notes: notes ?? null,
        status,
      })),
    ).toEqual(
      expect.arrayContaining([
        { name: HUMMUS, quantity: 1, notes: null, status: 'queued' },
        { name: CHICKEN, quantity: 1, notes: NOTE, status: 'queued' },
      ]),
    )
    expect(order.lines).toHaveLength(2)
  })

  await test.step('each line is queued at its kitchen station', async () => {
    const password = process.env.E2E_STAFF_PASSWORD
    if (!password)
      throw new Error('Set E2E_STAFF_PASSWORD after bootstrapping e2e.owner.')
    const signedIn = await request.post('/api/v1/staff/session', {
      headers: {
        Origin: new URL(process.env.E2E_BASE_URL || 'http://127.0.0.1:5173')
          .origin,
      },
      data: { login: 'e2e.owner', password },
    })
    expect(signedIn.ok()).toBe(true)
    const restaurant = `/api/v1/restaurants/${order.restaurant_id}`
    const stations = await getJson<Station[]>(request, `${restaurant}/stations`)
    const routed: {
      station: string
      name: string
      notes: string | null
      allergens: string[]
      status: string
    }[] = []
    for (const station of stations) {
      const queue = await getJson<StationQueue>(
        request,
        `${restaurant}/stations/${station.id}/queue`,
      )
      for (const ticket of queue.tickets) {
        if (ticket.order_id !== order.id) continue
        expect(ticket.display_number).toBe(order.display_number)
        expect(ticket.table_label).toBe(TABLE)
        for (const line of ticket.lines) {
          routed.push({
            station: station.name,
            name: line.name,
            notes: line.notes ?? null,
            allergens: line.allergens ?? [],
            status: line.status,
          })
        }
      }
    }
    expect(routed).toEqual(
      expect.arrayContaining([
        {
          station: 'Cold mezze',
          name: HUMMUS,
          notes: null,
          allergens: ['Sesame', 'Wheat'],
          status: 'queued',
        },
        {
          station: 'Grill',
          name: CHICKEN,
          notes: NOTE,
          allergens: [],
          status: 'queued',
        },
      ]),
    )
    expect(routed).toHaveLength(2)
  })
})
