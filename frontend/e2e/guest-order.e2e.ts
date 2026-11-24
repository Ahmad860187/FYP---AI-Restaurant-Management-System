import { devices, expect, test } from '@playwright/test'
import type { components } from '../src/api/schema'

type BillSummary = components['schemas']['BillSummary']

// SCRUM-55: a guest scans the table code with a phone set to Arabic, orders hummus
// with a nut allergy, and the order reaches the cold mezze station and the table's
// bill like a waiter's. Synthetic dishes from backend/scripts/seed.py.
const RESTAURANT = 'c8fc168c-b516-5055-8a32-7ab06d0332f6'
const HUMMUS_AR = 'حمص مع خبز دافئ'
const NUTS_AR = 'مكسرات'

test('a guest order from the table QR code reaches its station and the table bill', async ({
  page,
  browser,
  baseURL,
}) => {
  const password = process.env.E2E_STAFF_PASSWORD
  if (!password)
    throw new Error('Bootstrap e2e.owner and set E2E_STAFF_PASSWORD.')
  // A fresh table per run, so repeated runs never read an older ticket.
  const table = 'Q' + Date.now().toString(36).slice(-7)

  await test.step('the kitchen watches the cold mezze station', async () => {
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
  })

  const phone = await browser.newContext({
    ...devices['Pixel 7'],
    locale: 'ar-LB',
    baseURL,
  })
  const guest = await phone.newPage()
  let number = ''
  await test.step('the guest orders in Arabic with a nut allergy', async () => {
    await guest.goto(`/#/table/${table}`)
    await expect(guest.locator('html')).toHaveAttribute('dir', 'rtl')
    await guest.getByRole('button', { name: `أضف ${HUMMUS_AR}` }).click()
    const order = guest.getByRole('region', { name: /طلبك/ })
    await order.getByRole('button', { name: 'حساسية الضيف' }).click()
    await order.getByRole('textbox', { name: 'حساسية أخرى' }).fill(NUTS_AR)
    await order.getByRole('button', { name: 'أضف الحساسية' }).click()
    await order.getByRole('button', { name: 'مراجعة الطلب' }).click()
    await guest
      .getByRole('dialog')
      .getByRole('button', { name: 'أرسل الطلب' })
      .click()
    const sent = guest.getByText(/تم إرسال الطلب #\d+ إلى المطبخ/)
    await expect(sent).toBeVisible()
    number = /#(\d+)/.exec((await sent.textContent()) ?? '')![1]
  })

  await test.step('the ticket reaches the station like a waiter order', async () => {
    const ticket = page.getByRole('article', {
      name: `Order ${number}`,
      exact: true,
    })
    await expect(
      ticket.getByRole('heading', {
        name: '1 × Hummus & warm pita',
        exact: true,
      }),
    ).toBeVisible({ timeout: 5000 })
    await expect(ticket).toContainText(`Table ${table}`)
    await expect(ticket).toContainText(`Allergy: ${NUTS_AR}`)
  })

  await test.step('the order is on the table bill', async () => {
    const response = await page.request.get(
      `/api/v1/restaurants/${RESTAURANT}/bills`,
    )
    expect(response.ok()).toBe(true)
    const bills = (await response.json()) as BillSummary[]
    const bill = bills.find((entry) => entry.display_number === number)
    expect(bill?.table_label).toBe(table)
    expect(bill?.total).toEqual({ amount: '6.50', currency: 'USD' })
  })
  await phone.close()
})
