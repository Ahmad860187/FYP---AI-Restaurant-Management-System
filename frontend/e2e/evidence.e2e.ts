import { expect, test } from '@playwright/test'

test('one-tap evidence shows exact synthetic records on desktop and phone', async ({
  page,
}) => {
  const rows = [
    {
      label: 'USD',
      measures: [{ name: 'net_sales', value: '22.25', unit: 'USD' }],
    },
  ]
  const period = { start_date: '2026-11-13', end_date: '2026-11-13' }
  await page.route('**/api/v1/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    let json: unknown = {
      restaurant_id: 'test',
      currency: 'USD',
      categories: [],
      items: [],
    }
    if (path.endsWith('/staff/session'))
      json = { login: 'synthetic.owner', csrf_token: 'synthetic-token' }
    if (path.endsWith('/staff/access'))
      json = { permissions: ['reports.read'], owner: true }
    if (path.endsWith('/metrics/query'))
      json = {
        status: 'ok',
        rows,
        interpretation: {
          restaurant_name: 'Synthetic demo restaurant',
          timezone: 'Asia/Beirut',
          period: {
            ...period,
            description: '13 Nov 2026 · 04:00 to 04:00 Asia/Beirut',
          },
          notes: ['Dish sales are line prices before order discounts.'],
          defaults_applied: [],
          filters: { channel: 'all' },
        },
        evidence: {
          record_count: 2,
          ids_truncated: false,
          record_ids: ['synthetic-dinner-order', 'synthetic-late-order'],
          recompute: { metric: 'sales_summary', period },
        },
      }
    if (path.endsWith('/evidence')) {
      expect(route.request().postDataJSON().period).toEqual(period)
      json = {
        rows,
        record_count: 2,
        offset: 0,
        next_offset: null,
        record_kind: 'order',
        records: [
          {
            id: 'synthetic-dinner-order',
            values: {
              currency: 'USD',
              gross_sales: '17.50',
              discounts: '1.75',
              net_sales: '15.75',
            },
          },
          {
            id: 'synthetic-late-order',
            values: {
              currency: 'USD',
              gross_sales: '6.50',
              discounts: '0.00',
              net_sales: '6.50',
            },
          },
        ],
      }
    }
    await route.fulfill({ json })
  })
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/#/insights')
  await page.getByLabel('Business date').fill('2026-11-13')
  await page.getByRole('button', { name: 'Show figures' }).click()
  await expect(page.getByText(/USD\s*22.25/)).toBeVisible()
  await page.screenshot({
    path: 'test-results/report-page-desktop.png',
    fullPage: true,
  })
  await page.getByRole('button', { name: 'View evidence' }).click()
  await expect(
    page.getByRole('dialog', { name: 'Source records' }),
  ).toContainText('15.75')
  for (const width of [1440, 880, 390]) {
    await page.setViewportSize({ width, height: 1000 })
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBe(true)
    const drawer = page.getByRole('dialog', { name: 'Source records' })
    const box = await drawer.boundingBox()
    expect(box!.x).toBe(width - Math.min(576, width))
    expect(box!.y).toBe(0)
    expect(box!.height).toBe(1000)
    await page.screenshot({
      path: `test-results/evidence-${width}.png`,
      fullPage: false,
    })
  }
  await page.getByRole('button', { name: 'Back to report' }).click()
  await expect(
    page.getByRole('button', { name: 'View evidence' }),
  ).toBeFocused()
  await page.screenshot({
    path: 'test-results/report-page-phone.png',
    fullPage: true,
  })
  for (const [language, heading, action] of [
    ['ar', 'التقارير والأدلة', 'عرض الأدلة'],
    ['fr', 'Rapports et justificatifs', 'Voir les justificatifs'],
  ]) {
    await page.locator('.language-picker select').selectOption(language)
    await expect(page.getByRole('heading', { level: 1 })).toHaveText(heading)
    await page.getByRole('button', { name: action }).click()
    await expect(page.locator('.evidence-sources')).toContainText(
      language === 'fr' ? '15,75' : '15.75',
    )
    await expect(page.locator('.evidence-workspace')).toHaveAttribute(
      'dir',
      language === 'ar' ? 'rtl' : 'ltr',
    )
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth,
      ),
    ).toBe(true)
    await page.screenshot({
      path: `test-results/evidence-${language}.png`,
      fullPage: false,
    })
    await page.keyboard.press('Escape')
    await expect(page.getByRole('dialog')).toHaveCount(0)
    await expect(page.getByRole('button', { name: action })).toBeFocused()
  }
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.locator('.language-picker select').selectOption('ar')
  await page.locator('.evidence-report button[aria-haspopup="dialog"]').click()
  const rtlBox = await page.locator('.evidence-sources').boundingBox()
  expect(rtlBox!.x).toBe(0)
  await page.screenshot({ path: 'test-results/report-drawer-ar-desktop.png' })
  await page.keyboard.press('Escape')
  await page.locator('.language-picker select').selectOption('en')
  await page.getByRole('button', { name: 'View evidence' }).click()
  const drawerBox = await page.getByRole('dialog').boundingBox()
  await page.mouse.click(drawerBox!.x - 20, 100)
  await expect(page.getByRole('dialog')).toHaveCount(0)
  await expect(
    page.getByRole('button', { name: 'View evidence' }),
  ).toBeFocused()
})
