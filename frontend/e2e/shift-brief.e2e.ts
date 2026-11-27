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
          evidence: {
            recompute: {
              metric: 'sales_summary',
              period: { start_date: '2026-11-24', end_date: '2026-11-24' },
            },
            record_count: 2,
          },
          status: empty ? 'unavailable' : 'ok',
          rows: empty
            ? []
            : [
                {
                  label: 'USD',
                  measures: [
                    { name: 'net_sales', value: '22.25', unit: 'USD' },
                    { name: 'orders', value: '2', unit: 'orders' },
                    { name: 'discounts', value: '1.75', unit: 'USD' },
                  ],
                },
              ],
          interpretation: {
            notes: [],
            period: { description: 'Yesterday 04:00 to 04:00' },
          },
        },
        sold_out: {
          evidence: {
            recompute: {
              metric: 'sold_out_time',
              period: { start_date: '2026-11-24', end_date: '2026-11-24' },
            },
            record_count: 1,
          },
          rows: empty
            ? []
            : [
                {
                  label: 'Hummus & warm pita',
                  measures: [
                    { name: 'hours_sold_out', value: '3.50', unit: 'hours' },
                  ],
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
                changed_at: '2026-11-24T13:00:00Z',
              },
            ],
      }
    if (path.endsWith('/insights/evidence')) {
      const body = route.request().postDataJSON()
      expect(body.period).toEqual({
        start_date: '2026-11-24',
        end_date: '2026-11-24',
      })
      const sold = body.metric === 'sold_out_time'
      json = {
        record_count: sold ? 1 : 2,
        next_offset: null,
        rows: sold
          ? [
              {
                label: 'Hummus & warm pita',
                measures: [
                  { name: 'hours_sold_out', value: '3.50', unit: 'hours' },
                ],
              },
            ]
          : [
              {
                label: 'USD',
                measures: [
                  { name: 'net_sales', value: '22.25', unit: 'USD' },
                  { name: 'orders', value: '2', unit: 'orders' },
                  { name: 'discounts', value: '1.75', unit: 'USD' },
                ],
              },
            ],
        record_kind: sold ? 'unavailability_period' : 'order',
        records: sold
          ? [
              {
                id: 'synthetic-sold-out-period',
                values: {
                  dish_name: 'Hummus & warm pita',
                  counted_from: '2026-11-24T12:00:00+02:00',
                  counted_until: '2026-11-24T15:30:00+02:00',
                  counted_hours: '3.5',
                },
              },
            ]
          : [
              {
                id: 'synthetic-order-101',
                values: {
                  display_number: 101,
                  gross_sales: '16.00',
                  discounts: '1.75',
                  net_sales: '14.25',
                  currency: 'USD',
                },
              },
              {
                id: 'synthetic-order-102',
                values: {
                  display_number: 102,
                  gross_sales: '8.00',
                  discounts: '0.00',
                  net_sales: '8.00',
                  currency: 'USD',
                },
              },
            ],
      }
    }
    if (path.endsWith('/brief/price-evidence')) {
      expect(
        new URL(route.request().url()).searchParams.get('business_date'),
      ).toBe('2026-11-24')
      json = {
        record_count: 1,
        next_offset: null,
        records: [
          {
            source_id: 3,
            name: 'Tahini',
            old_unit_cost: '0.123456',
            new_unit_cost: '0.234567',
            currency: 'USD',
            base_unit: 'g',
            changed_at: '2026-11-24T13:00:00Z',
          },
        ],
      }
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
  for (const [index, name, text] of [
    [0, 'sales', '14.25'],
    [1, 'prices', '0.123456'],
    [2, 'sold-out', '3.5'],
  ] as const) {
    await page.getByRole('button', { name: 'View evidence' }).nth(index).click()
    const evidence = page.getByRole('region', { name: 'Source records' })
    await expect(evidence).toContainText(text)
    await expect(evidence).toHaveAttribute('aria-busy', 'false')
    await expect(evidence.getByRole('alert')).toHaveCount(0)
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true)
    await evidence.screenshot({
      path: `test-results/brief-evidence-${name}.png`,
    })
    await page.getByRole('button', { name: 'Back to brief' }).click()
  }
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
    await page.locator('.brief-evidence-link').first().click()
    await expect(page.locator('.brief-evidence')).toContainText(
      language === 'fr' ? '14,25' : '14.25',
    )
    await expect(page.locator('.brief-evidence')).toHaveAttribute(
      'aria-busy',
      'false',
    )
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true)
    await page
      .locator('.brief-evidence')
      .screenshot({ path: `test-results/brief-evidence-${language}.png` })
    await page.locator('.brief-evidence button').last().click()
  }
  await page.locator('.language-picker select').selectOption('en')
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.locator('.brief-evidence-link').first().click()
  await expect(page.locator('.brief-evidence')).toContainText('14.25')
  await page.screenshot({
    path: 'test-results/brief-evidence-desktop.png',
    fullPage: true,
  })
  await page.locator('.brief-evidence button').last().click()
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
