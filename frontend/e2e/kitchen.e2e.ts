import { randomUUID } from 'node:crypto'
import { writeFile } from 'node:fs/promises'
import { expect, test } from '@playwright/test'
import type { components } from '../src/api/schema'

type Menu = components['schemas']['Menu']
type Order = components['schemas']['Order']

test('a confirmed order reaches only its station within three seconds and advances in one touch', async ({
  page,
  request,
  context,
}, testInfo) => {
  const password = process.env.E2E_STAFF_PASSWORD
  if (!password)
    throw new Error('Bootstrap e2e.owner and set E2E_STAFF_PASSWORD.')
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/#/staff')
  await page.getByLabel('Login', { exact: true }).fill('e2e.owner')
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Role permissions' }),
  ).toBeVisible()
  await page.getByRole('link', { name: 'Kitchen', exact: true }).click()
  await page
    .getByRole('combobox', { name: 'Station', exact: true })
    .selectOption({ label: 'Cold mezze' })
  await expect(
    page.getByText('Live · Up to date', { exact: true }),
  ).toBeVisible()
  const menu = (await (
    await request.get(
      '/api/v1/restaurants/c8fc168c-b516-5055-8a32-7ab06d0332f6/menu',
    )
  ).json()) as Menu
  const hummus = menu.items.find((i) => i.name === 'Hummus & warm pita')!
  const chicken = menu.items.find((i) => i.name === 'Lemon herb chicken')!
  const key = randomUUID()
  const started = Date.now()
  const response = await request.post(
    `/api/v1/restaurants/${menu.restaurant_id}/orders`,
    {
      headers: { 'Idempotency-Key': key },
      data: {
        channel: 'dine_in',
        table_label: 'LIVE',
        lines: [
          { menu_item_id: hummus.id, quantity: 1, notes: 'No garlic' },
          { menu_item_id: chicken.id, quantity: 1 },
        ],
      },
    },
  )
  expect(response.status()).toBe(201)
  const order = (await response.json()) as Order
  const ticket = page.getByRole('article', {
    name: `Order ${order.display_number}`,
    exact: true,
  })
  await expect(
    ticket.getByRole('heading', {
      name: '1 × Hummus & warm pita',
      exact: true,
    }),
  ).toBeVisible({ timeout: 3000 })
  const latency = Date.now() - started
  expect(latency).toBeLessThan(3000)
  await expect(ticket).not.toContainText('Lemon herb chicken')
  await expect(ticket).toContainText('Allergens: Sesame, Wheat')
  await expect(ticket).toContainText('Note: No garlic')
  const primary = ticket.getByRole('button', {
    name: 'Start cooking',
    exact: true,
  })
  const box = await primary.boundingBox()
  expect(box!.height).toBeGreaterThanOrEqual((12 * 96) / 25.4)
  expect(box!.width).toBeGreaterThanOrEqual((12 * 96) / 25.4)
  await writeFile(
    testInfo.outputPath('dispatch.json'),
    JSON.stringify({ dispatch_ms: latency, target_css_px: box }),
  )
  await testInfo.attach('dispatch-and-target-size', {
    body: JSON.stringify({ dispatch_ms: latency, target_css_px: box }),
    contentType: 'application/json',
  })
  await page.screenshot({ path: testInfo.outputPath('kitchen-laptop.png') })
  await context.setOffline(true)
  await expect(primary).toBeDisabled()
  await context.setOffline(false)
  await expect(primary).toBeEnabled()
  await primary.click()
  await expect(
    ticket.getByRole('button', { name: 'Mark ready', exact: true }),
  ).toBeVisible()
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await ticket.getByRole('button', { name: 'Mark ready', exact: true }).click()
  await expect(
    ticket.getByRole('button', { name: 'Mark served', exact: true }),
  ).toBeVisible()
  await ticket.getByRole('button', { name: 'Mark served', exact: true }).click()
  await expect(ticket).toHaveCount(0)
  const saved = await request.get(
    `/api/v1/restaurants/${menu.restaurant_id}/orders/${order.id}`,
    { headers: { 'Order-Receipt-Key': key } },
  )
  expect(saved.ok()).toBe(true)
  const receipt = (await saved.json()) as Order
  expect(receipt.lines.find((l) => l.name === hummus.name)?.status).toBe(
    'served',
  )
  expect(receipt.lines.find((l) => l.name === chicken.name)?.status).toBe(
    'queued',
  )
})
