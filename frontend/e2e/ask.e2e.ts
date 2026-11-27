import { expect, test } from '@playwright/test'

// CI runs the backend with the AI off (AI_ENABLED=false), so the real endpoint
// answers 200 with status "unavailable" and the reason "disabled".
test('owner asks a question and is told the assistant is off', async ({
  page,
}) => {
  const password = process.env.E2E_STAFF_PASSWORD
  if (!password)
    throw new Error('Set E2E_STAFF_PASSWORD after bootstrapping e2e.owner.')
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#/staff')
  await page.getByLabel('Login', { exact: true }).fill('e2e.owner')
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Role permissions' }),
  ).toBeVisible()
  await page.goto('/#/ask')
  await expect(
    page.getByRole('heading', { name: 'Ask about your restaurant' }),
  ).toBeVisible()
  await page
    .getByLabel('Your question', { exact: true })
    .fill('How much did we sell last week?')
  await page.getByRole('button', { name: 'Ask', exact: true }).click()
  await expect(
    page.getByRole('heading', {
      name: 'The assistant cannot answer right now',
    }),
  ).toBeVisible()
  await expect(
    page.getByText(
      'The assistant is switched off for this restaurant. Your reports are not affected.',
    ),
  ).toBeVisible()
  await page.screenshot({ path: 'test-results/ask-unavailable.png' })
})
