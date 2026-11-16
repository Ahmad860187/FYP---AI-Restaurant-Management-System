import { expect, test } from '@playwright/test'

// Synthetic API responses make outage/recovery tests independent of a live DB.
const menu = {
  restaurant_id: 'c8fc168c-b516-5055-8a32-7ab06d0332f6',
  currency: 'USD',
  categories: [{ id: 'mezze', name: 'Mezze', sort_order: 0 }],
  items: [
    {
      id: 'hummus',
      category_id: 'mezze',
      name: 'Hummus',
      description: 'Chickpeas',
      price: { amount: '6.50', currency: 'USD' },
      available: true,
      allergens: ['Sesame'],
      sort_order: 0,
    },
  ],
}

const order = {
  id: 'order-1',
  restaurant_id: menu.restaurant_id,
  display_number: '1',
  channel: 'dine_in',
  table_label: 'T12',
  lines: [
    {
      id: 'line-1',
      menu_item_id: 'hummus',
      name: 'Hummus',
      quantity: 1,
      notes: null,
      unit_price: { amount: '6.50', currency: 'USD' },
      line_total: { amount: '6.50', currency: 'USD' },
      status: 'queued',
    },
  ],
  total: { amount: '6.50', currency: 'USD' },
  created_at: '2026-11-15T10:00:00Z',
}

test('offline confirmation keeps the draft, shows a timer across screens, and never auto-submits', async ({
  page,
  context,
}) => {
  let orders = 0
  let offline = false
  await page.setViewportSize({ width: 390, height: 844 })
  await page.route('**/api/v1/**', async (route) => {
    // Offline means no server answers, whatever the browser emulation does with routes.
    if (offline) {
      await route.abort('internetdisconnected')
      return
    }
    if (route.request().method() === 'POST') orders++
    if (route.request().url().includes('/staff/')) {
      await route.fulfill({
        status: 401,
        json: { code: 'authentication_required', message: 'Sign in.' },
      })
      return
    }
    await route.fulfill({ json: menu })
  })
  await page.goto('/#/menu')
  await page.getByRole('button', { name: 'Add Hummus', exact: true }).click()
  await page.getByRole('button', { name: 'Review order', exact: true }).click()
  offline = true
  await context.setOffline(true)
  const dialog = page.getByRole('dialog')
  await expect(dialog.getByRole('timer')).toBeVisible()
  await dialog.getByRole('button', { name: 'Place order' }).click()
  await expect(dialog.getByRole('alert')).toContainText('No request was sent')
  expect(orders).toBe(0)
  await expect(dialog).toContainText('Hummus')
  await page.screenshot({
    path: test.info().outputPath('offline-phone-dialog.png'),
  })
  await dialog.getByRole('button', { name: 'Continue editing' }).click()
  for (const route of ['/kitchen', '/staff', '/bills', '/missing']) {
    await page.evaluate((route) => {
      window.location.hash = route
    }, route)
    await expect(page.getByRole('timer')).toBeVisible()
  }
  await expect(page.getByRole('timer')).not.toHaveText('Disconnected for 0 s', {
    timeout: 4000,
  })
  offline = false
  await context.setOffline(false)
  await expect(page.getByRole('timer')).toHaveCount(0)
  expect(orders).toBe(0)
})

test('an in-restaurant server outranks the browser offline hint (SCRUM-111)', async ({
  page,
}) => {
  // Internet down, restaurant network up (ADR-0003): the browser reports offline,
  // but the local server keeps answering.
  await page.addInitScript(() => {
    let online = true
    Object.defineProperty(Navigator.prototype, 'onLine', {
      configurable: true,
      get: () => online,
    })
    Object.assign(window, {
      reportOffline: () => {
        online = false
        window.dispatchEvent(new Event('offline'))
      },
    })
  })
  let orders = 0
  await page.route('**/api/v1/**', async (route) => {
    if (route.request().url().includes('/staff/')) {
      await route.fulfill({
        status: 401,
        json: { code: 'authentication_required', message: 'Sign in.' },
      })
      return
    }
    if (route.request().method() === 'POST') {
      orders++
      await route.fulfill({ status: 201, json: order })
      return
    }
    await route.fulfill({ json: menu })
  })
  await page.goto('/#/menu')
  await page.getByRole('button', { name: 'Add Hummus', exact: true }).click()
  await page.evaluate(() =>
    (window as unknown as { reportOffline: () => void }).reportOffline(),
  )
  await expect(page.getByRole('timer')).toBeVisible()
  // The next connection check reaches the server, so service carries on.
  await expect(page.getByRole('timer')).toHaveCount(0, { timeout: 15000 })
  expect(await page.evaluate(() => navigator.onLine)).toBe(false)
  await page.getByRole('button', { name: 'Review order', exact: true }).click()
  await page
    .getByRole('dialog')
    .getByRole('button', { name: 'Place order' })
    .click()
  await expect(page.getByText('Order #1 saved')).toBeVisible()
  expect(orders).toBe(1)
})

test('server failure is visible even when the browser reports online', async ({
  page,
}) => {
  let failed = false
  await page.route('**/api/v1/**', async (route) => {
    if (failed) await route.abort('connectionrefused')
    else if (route.request().url().includes('/staff/'))
      await route.fulfill({
        status: 401,
        json: { code: 'authentication_required', message: 'Sign in.' },
      })
    else await route.fulfill({ json: menu })
  })
  await page.goto('/#/menu')
  await expect(
    page.getByRole('heading', { name: 'Hummus', exact: true }),
  ).toBeVisible()
  failed = true
  await expect(page.getByRole('timer')).toBeVisible({ timeout: 15000 })
  expect(await page.evaluate(() => navigator.onLine)).toBe(true)
  failed = false
  await expect(page.getByRole('timer')).toHaveCount(0, { timeout: 15000 })
})
