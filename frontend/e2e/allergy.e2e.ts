import { expect, test } from '@playwright/test'
import type { components } from '../src/api/schema'

type Order = components['schemas']['Order']
type Station = components['schemas']['Station']
type StationQueue = components['schemas']['StationQueue']

// SCRUM-39: a guest's stated allergy must reach the kitchen. These steps use real
// pointer taps, which a unit test cannot: typing moves focus, and a tap that lands
// after the layout shifts (or races a blur) could lose or undo an allergy.
const HUMMUS = 'Hummus & warm pita' // synthetic seed dish, Cold mezze station

test('typed and tapped guest allergies reach the kitchen ticket in one tap each', async ({
  page,
  request,
}) => {
  await page.goto('/#/menu')
  await page.getByRole('button', { name: `Add ${HUMMUS}`, exact: true }).click()
  await page.getByRole('button', { name: 'Takeaway', exact: true }).click()
  const order = page.getByRole('complementary', { name: /current order/i })
  await order.getByRole('button', { name: 'Guest allergy' }).click()
  const other = order.getByLabel('Other allergy')

  await test.step('typing an allergy, then tapping the same menu chip, keeps it', async () => {
    await other.fill('sesame')
    const chip = order
      .getByRole('group', { name: 'Allergens on the menu' })
      .getByRole('button', { name: 'Sesame', exact: true })
    await chip.click()
    await expect(chip).toHaveAttribute('aria-pressed', 'true')
  })

  await test.step('a typed allergy survives leaving the screen and can be retyped', async () => {
    await other.fill('Kiwi')
    await page.evaluate(() => {
      window.location.hash = '/kitchen'
    })
    await page.evaluate(() => {
      window.location.hash = '/orders/new'
    })
    await expect(other).toHaveValue('Kiwi')
    // Clear it key by key, as a waiter would, then type the right one.
    await other.click()
    await page.keyboard.press('ControlOrMeta+A')
    await page.keyboard.press('Backspace')
    await expect(other).toHaveValue('')
    await page.keyboard.type('Mango')
    await expect(other).toHaveValue('Mango')
  })

  const placed =
    await test.step('an allergy typed but not added goes to review on the first tap', async () => {
      await order.getByRole('button', { name: 'Review order' }).click()
      const review = page.getByRole('dialog', {
        name: 'Review order',
        exact: true,
      })
      await expect(review).toContainText('Allergy: Sesame, Mango')
      const response = page.waitForResponse(
        (r) =>
          r.request().method() === 'POST' &&
          new URL(r.url()).pathname.endsWith('/orders'),
      )
      await review.getByRole('button', { name: 'Place order' }).click()
      const saved = await response
      expect(saved.status()).toBe(201)
      return (await saved.json()) as Order
    })
  expect(placed.lines.map((line) => line.allergen_requirements)).toEqual([
    ['Sesame', 'Mango'],
  ])

  await test.step('the station queue carries the stated allergies', async () => {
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
    const restaurant = `/api/v1/restaurants/${placed.restaurant_id}`
    const stations = (await (
      await request.get(`${restaurant}/stations`)
    ).json()) as Station[]
    const stated: string[][] = []
    for (const station of stations) {
      const queue = (await (
        await request.get(`${restaurant}/stations/${station.id}/queue`)
      ).json()) as StationQueue
      for (const ticket of queue.tickets) {
        if (ticket.order_id !== placed.id) continue
        for (const line of ticket.lines)
          stated.push(line.allergen_requirements ?? [])
      }
    }
    expect(stated).toEqual([['Sesame', 'Mango']])
  })
})
