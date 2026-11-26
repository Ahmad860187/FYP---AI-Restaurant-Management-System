import { expect, test } from '@playwright/test'

test('the collapsed brief fits a phone and omits empty recorded-event sections', async ({
  page,
}) => {
  let empty = false
  await page.setViewportSize({ width: 390, height: 844 })
  await page.route('**/api/v1/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    let json: unknown = {
      restaurant_id: 'test',
      currency: 'USD',
      categories: [],
      items: [],
    }
    if (path.endsWith('/staff/session'))
      json = { login: 'synthetic.owner', csrf_token: 'synthetic' }
    if (path.endsWith('/staff/access')) json = { owner: true }
    if (path.endsWith('/insights/brief'))
      json = {
        restaurant_name: 'Synthetic restaurant',
        timezone: 'Asia/Beirut',
        business_date: '2026-11-24',
        generated_at: '2026-11-25T07:00:00Z',
        notes: [],
        missing_inputs: [
          'Demand forecast',
          'Preparation quantities',
          'Previous shift problems and actions',
          'Scheduled delivery before shift start',
        ],
        sales: {
          status: empty ? 'unavailable' : 'ok',
          rows: empty
            ? []
            : [
                {
                  label: 'USD',
                  measures: [
                    { name: 'net_sales', value: '22.25' },
                    { name: 'orders', value: '2' },
                    { name: 'discounts', value: '1.75' },
                  ],
                },
              ],
          interpretation: {
            notes: [],
            period: { description: 'Yesterday 04:00 to 04:00' },
          },
        },
        sold_out: {
          rows: empty
            ? []
            : [
                {
                  label: 'Hummus & warm pita',
                  measures: [{ name: 'hours_sold_out', value: '3.50' }],
                },
              ],
          interpretation: { notes: [] },
        },
        price_rise_count: empty ? 0 : 1,
        price_rises: empty
          ? []
          : [
              {
                source_id: 3,
                name: 'Tahini',
                old_unit_cost: '0.123456',
                new_unit_cost: '0.234567',
                currency: 'USD',
                base_unit: 'g',
              },
            ],
      }
    await route.fulfill({ json })
  })
  await page.goto('/#/brief')
  await expect(page.getByText(/USD\s*22.25/)).toBeVisible()
  const box = await page
    .getByRole('region', { name: 'Shift brief', exact: true })
    .boundingBox()
  expect(box!.y + box!.height).toBeLessThanOrEqual(844)
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true)
  await page.screenshot({ path: 'test-results/shift-brief-phone.png' })
  for (const [language, title, refresh] of [
    ['ar', 'موجز ما قبل الوردية', 'تحديث الموجز'],
    ['fr', 'Brief avant service', 'Actualiser le brief'],
  ]) {
    await page.locator('.language-picker select').selectOption(language)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(title)
    await expect(page.getByRole('button', { name: refresh })).toBeVisible()
    await expect(page.locator('.shift-brief')).toHaveAttribute(
      'dir',
      language === 'ar' ? 'rtl' : 'ltr',
    )
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true)
    await page.screenshot({
      path: `test-results/brief-${language}.png`,
      fullPage: true,
    })
  }
  await page.locator('.language-picker select').selectOption('en')
  empty = true
  await page.getByRole('button', { name: 'Refresh brief' }).click()
  await expect(
    page.getByRole('region', { name: 'Yesterday’s figures' }),
  ).toHaveCount(0)
  await expect(
    page.getByRole('region', { name: 'Ingredient price rises' }),
  ).toHaveCount(0)
  await expect(
    page.getByRole('region', { name: 'Sold out yesterday' }),
  ).toHaveCount(0)
})
