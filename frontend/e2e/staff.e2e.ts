import { expect, test } from '@playwright/test'

test('owner signs in and edits the live Waiter permissions', async ({
  page,
}) => {
  const password = process.env.E2E_STAFF_PASSWORD
  if (!password)
    throw new Error('Set E2E_STAFF_PASSWORD after bootstrapping e2e.owner.')
  await page.setViewportSize({ width: 1440, height: 1000 })
  await page.goto('/#/staff')
  await page.getByLabel('Login', { exact: true }).fill('e2e.owner')
  await page.getByLabel('Password', { exact: true }).fill(password)
  await page.getByRole('button', { name: 'Sign in', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Role permissions' }),
  ).toBeVisible()
  const role = page.getByRole('group', { name: 'Waiter', exact: true })
  const report = role.getByLabel('View reports', { exact: true })
  const original = await report.isChecked()
  await report.setChecked(!original)
  await role
    .getByRole('button', { name: 'Save Waiter permissions', exact: true })
    .click()
  await expect(
    page.getByRole('status').filter({ hasText: 'Permissions saved.' }),
  ).toHaveText('Permissions saved.')
  await page.reload()
  await expect(report).toBeChecked({ checked: !original })
  await page
    .getByRole('heading', { name: 'Role permissions' })
    .scrollIntoViewIfNeeded()
  await page.screenshot({ path: 'test-results/staff-owner.png' })
  await report.setChecked(original)
  await role
    .getByRole('button', { name: 'Save Waiter permissions', exact: true })
    .click()
  await expect(
    page.getByRole('status').filter({ hasText: 'Permissions saved.' }),
  ).toHaveText('Permissions saved.')
  await page.getByRole('button', { name: 'Sign out', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Staff sign in' }),
  ).toBeVisible()
})
