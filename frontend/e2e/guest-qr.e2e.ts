import { expect, test } from '@playwright/test'

// SCRUM-54: a guest scans the table code with a phone set to Arabic (the
// guest-phone project). Synthetic dishes from backend/scripts/seed.py; the
// pistachio cloud has no translation and is sold out.
const TABLE = 'T7'
const HUMMUS_AR = 'حمص مع خبز دافئ'
const UNTRANSLATED = 'Pistachio cloud'
// Lighthouse's "Slow 4G" profile and a mid-range phone's CPU.
const SLOW_4G = {
  offline: false,
  latency: 150,
  downloadThroughput: (1.6 * 1024 * 1024) / 8,
  uploadThroughput: (750 * 1024) / 8,
}
const CPU_SLOWDOWN = 4
const USABLE_WITHIN_MS = 3000
// Timing an unbundled dev server says nothing about guests; see playwright.config.ts.
const servesBuild = !process.env.E2E_BASE_URL || !!process.env.E2E_BUILD_URL

test('a guest reads the menu in Arabic from a table code on a slow phone', async ({
  page,
}) => {
  const cdp = await page.context().newCDPSession(page)
  await cdp.send('Network.enable')
  await cdp.send('Network.emulateNetworkConditions', SLOW_4G)
  await cdp.send('Emulation.setCPUThrottlingRate', { rate: CPU_SLOWDOWN })
  const scripts: string[] = []
  page.on('request', (request) => {
    if (request.resourceType() === 'script') scripts.push(request.url())
  })
  // Marks the moment the first dish is on the page, counted from navigation
  // start; Playwright's own polling would add up to half a second.
  await page.addInitScript((name) => {
    new MutationObserver((_, observer) => {
      const headings = document.querySelectorAll('article h3')
      if ([...headings].some((heading) => heading.textContent === name)) {
        performance.mark('menu-usable')
        observer.disconnect()
      }
    }).observe(document, { childList: true, subtree: true })
  }, HUMMUS_AR)

  await page.goto(`/#/table/${TABLE}`)
  const hummusCard = page
    .getByRole('article')
    .filter({ has: page.getByRole('heading', { name: HUMMUS_AR }) })
  await expect(hummusCard).toBeVisible()
  const elapsed = await page.evaluate(() =>
    Math.round(performance.getEntriesByName('menu-usable')[0].startTime),
  )
  test.info().annotations.push({
    type: 'menu usable after',
    description: `${elapsed} ms (Slow 4G, ${CPU_SLOWDOWN}x CPU)`,
  })

  if (servesBuild) expect(elapsed).toBeLessThan(USABLE_WITHIN_MS)
  else
    test.info().annotations.push({
      type: 'speed not checked',
      description: 'Set E2E_BUILD_URL to time a production build.',
    })

  await test.step('in Arabic where a translation exists', async () => {
    await expect(page.locator('html')).toHaveAttribute('lang', 'ar')
    await expect(page.locator('html')).toHaveAttribute('dir', 'rtl')
    await expect(page.getByText(`الطاولة ${TABLE}`)).toBeVisible()
    await expect(hummusCard).toContainText('6.50')
    await expect(
      page.getByRole('heading', { name: UNTRANSLATED }),
    ).toBeVisible()
  })

  await test.step('no sign-in or staff tools; only available dishes can be added', async () => {
    await expect(page.locator('input[type="password"]')).toHaveCount(0)
    await expect(page.getByRole('navigation')).toHaveCount(0)
    await expect(hummusCard.getByRole('button')).toHaveCount(1)
    await expect(
      page
        .getByRole('article')
        .filter({ has: page.getByRole('heading', { name: UNTRANSLATED }) })
        .getByRole('button'),
    ).toHaveCount(0)
    // The staff, kitchen and waiter ordering code is never downloaded.
    expect(
      scripts.filter((url) =>
        /\/(App|StaffWorkspace|KitchenWorkspace)[.-]/.test(
          new URL(url).pathname,
        ),
      ),
    ).toEqual([])
  })
})
