import { expect, test } from '@playwright/test'

test('supervisor refreshes the simulated PMS and keeps the last verified timestamp on failure', async ({ page }) => {
  test.setTimeout(60_000)
  await page.goto('/')
  await page.getByLabel('Username').fill('supervisor.york')
  await page.getByLabel('Password').fill('opspilot-demo')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('button', { name: 'Reservation enquiries' }).click()
  await page.getByLabel('Reservation reference').fill('DEMO-PMS')
  await page.getByRole('button', { name: 'Check eligibility' }).click()
  await expect(page.getByRole('heading', { name: 'Eligible for a standard refund' })).toBeVisible()
  await expect(page.getByText('Simulated PMS')).toBeVisible()
  await expect(page.getByText('Never synchronised')).toBeVisible()

  await page.getByRole('button', { name: 'Refresh from PMS' }).click()
  await expect(page.getByRole('heading', { name: 'Supervisor review available' })).toBeVisible()
  const lastSync = page.getByLabel('Last synchronised')
  await expect(lastSync).toHaveAttribute('datetime', /^20/)
  const timestamp = await lastSync.getAttribute('datetime')
  await page.route('**/pms/reservations/DEMO-PMS/refresh', route => route.fulfill({
    status: 503,
    json: { detail: { code: 'PMS_UNAVAILABLE', message: 'The PMS could not verify the current reservation. Try again later.' } },
  }))
  await page.getByRole('button', { name: 'Refresh from PMS' }).click()
  await expect(page.getByRole('alert')).toContainText('The PMS could not verify the current reservation.')
  await expect(lastSync).toHaveAttribute('datetime', timestamp!)

  await page.getByRole('button', { name: 'Sign out' }).click()
  await page.getByLabel('Username').fill('staff.york')
  await page.getByLabel('Password').fill('opspilot-demo')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByLabel('Reservation reference').fill('DEMO-PMS')
  await page.getByRole('button', { name: 'Check eligibility' }).click()
  await expect(page.getByLabel('Last synchronised')).toHaveAttribute('datetime', timestamp!)
  await expect(page.getByRole('button', { name: 'Refresh from PMS' })).toHaveCount(0)
})
