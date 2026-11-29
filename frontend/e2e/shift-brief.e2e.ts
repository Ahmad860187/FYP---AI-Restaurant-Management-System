import { expect, test } from '@playwright/test'

test('the collapsed brief fits a phone and omits empty recorded-event sections', async ({
  page,
}) => {
  let empty = false
  let shiftExpired = false
  const announcedShift = {
    id: 'db9b393a-fe62-4846-8af2-57fe37e98a40',
    starts_at: '2026-11-25T07:30:00Z',
    ends_at: '2026-11-25T12:00:00Z',
  }
  // A shared ingredient: the collapsed highlight must still fit one phone screen.
  const sharedDishes = Array.from({ length: 24 }, (_, index) => ({
    menu_item_id: `dish-${index + 1}`,
    name: `Synthetic dish ${index + 1}`,
  }))
  await page.setViewportSize({ width: 390, height: 844 })
  await page.route('**/api/v1/**', async (route) => {
    const { pathname: path, searchParams } = new URL(route.request().url())
    if (
      shiftExpired &&
      path.endsWith('/insights/brief') &&
      searchParams.get('shift_id') === announcedShift.id
    ) {
      await route.fulfill({ status: 404, json: { code: 'shift_not_found' } })
      return
    }
    let json: unknown = {
      restaurant_id: 'test',
      currency: 'USD',
      categories: [],
      items: [],
    }
    if (path.endsWith('/staff/session'))
      json = { login: 'synthetic.owner', csrf_token: 'synthetic' }
    if (path.endsWith('/staff/access')) json = { owner: true }
    if (path.endsWith('/insights/brief/notice'))
      json = { shift: announcedShift }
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
                rise_percent: '90.00',
                dishes: sharedDishes,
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
            rise_percent: '90.00',
            dishes: sharedDishes,
          },
        ],
      }
    }
    await route.fulfill({ json })
  })
  await page.goto('/#/menu')
  const briefRequest = page.waitForRequest((request) =>
    new URL(request.url()).pathname.endsWith('/insights/brief'),
  )
  await page
    .getByRole('link', { name: 'Your pre-shift brief is ready' })
    .click()
  await expect(page).toHaveURL(`/#/brief?shift_id=${announcedShift.id}`)
  expect(new URL((await briefRequest).url()).searchParams.get('shift_id')).toBe(
    announcedShift.id,
  )
  await expect(page.getByText(/USD\s*22.25/)).toBeVisible()
  await expect(
    page.getByRole('region', { name: 'Ingredient price rises' }),
  ).toContainText('+90.00% · Affects: Synthetic dish 1 and 23 more dishes')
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
    [1, 'prices', 'Synthetic dish 24'],
    [2, 'sold-out', '3.5'],
  ] as const) {
    await page.getByRole('button', { name: 'View evidence' }).nth(index).click()
    const evidence = page.getByRole('dialog', { name: 'Source records' })
    await expect(evidence).toContainText(text)
    const drawerBox = await evidence.boundingBox()
    expect(drawerBox!.x).toBe(0)
    expect(drawerBox!.y).toBe(0)
    expect(drawerBox!.width).toBe(390)
    expect(drawerBox!.height).toBe(844)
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
    await expect(
      page.getByRole('button', { name: 'View evidence' }).nth(index),
    ).toBeFocused()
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
    await page.locator('.evidence-drawer-close').click()
  }
  await page.locator('.language-picker select').selectOption('en')
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.locator('.brief-evidence-link').first().click()
  await expect(page.locator('.brief-evidence')).toContainText('14.25')
  await page.screenshot({
    path: 'test-results/brief-evidence-desktop.png',
    fullPage: true,
  })
  const desktopDrawer = page.getByRole('dialog', { name: 'Source records' })
  const desktopBox = await desktopDrawer.boundingBox()
  expect(desktopBox!.x).toBeGreaterThan(800)
  expect(desktopBox!.x + desktopBox!.width).toBe(1440)
  expect(desktopBox!.height).toBe(1000)
  await page.keyboard.press('Tab')
  await expect(
    desktopDrawer.getByRole('button', { name: 'Back to brief' }),
  ).toBeFocused()
  await page.keyboard.press('Tab')
  // Native modal dialogs can yield focus to browser chrome when tabbing past
  // their last control, but must never focus the inert brief behind them.
  expect(await desktopDrawer.evaluate((el) => el.matches(':modal'))).toBe(true)
  expect(
    await page.evaluate(
      () =>
        document.activeElement === document.body ||
        document.activeElement?.closest('.brief-evidence') !== null,
    ),
  ).toBe(true)
  await page.keyboard.press('Escape')
  await expect(desktopDrawer).toHaveCount(0)
  await expect(page.locator('.brief-evidence-link').first()).toBeFocused()
  await page.locator('.brief-evidence-link').first().click()
  await page.mouse.click(desktopBox!.x - 20, 100)
  await expect(desktopDrawer).toHaveCount(0)
  await expect(page.locator('.brief-evidence-link').first()).toBeFocused()
  await page.locator('.language-picker select').selectOption('ar')
  await page.locator('.brief-evidence-link').first().click()
  const rtlBox = await page.locator('.brief-evidence').boundingBox()
  expect(rtlBox!.x).toBe(0)
  expect(rtlBox!.width).toBe(desktopBox!.width)
  await page.screenshot({ path: 'test-results/brief-evidence-ar-desktop.png' })
  await page.keyboard.press('Escape')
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

  shiftExpired = true
  empty = false
  await page.reload()
  const expiredNotice = page.getByRole('alert')
  await expect(expiredNotice).toContainText(
    'This shift is no longer available.',
  )
  await expect(page.getByRole('button', { name: 'Refresh brief' })).toHaveCount(
    0,
  )
  const currentBriefRequest = page.waitForRequest((request) =>
    new URL(request.url()).pathname.endsWith('/insights/brief'),
  )
  await expiredNotice
    .getByRole('link', { name: 'Open the current brief' })
    .click()
  await expect(page).toHaveURL('/#/brief')
  expect(
    new URL((await currentBriefRequest).url()).searchParams.has('shift_id'),
  ).toBe(false)
  await expect(page.getByText(/USD\s*22.25/)).toBeVisible()
})
