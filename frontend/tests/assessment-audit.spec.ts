import { expect, test } from '@playwright/test'

test('supervisor can inspect assessment provenance after checking a reservation', async ({ page }) => {
  await page.goto('/')
  await page.getByLabel('Username').fill('supervisor.york')
  await page.getByLabel('Password').fill('opspilot-demo')
  await page.getByRole('button', { name: 'Sign in' }).click()
  await page.getByRole('button', { name: 'Reservation enquiries' }).click()
  await page.getByLabel('Reservation reference').fill('DEMO-FLEX')
  await page.getByRole('button', { name: 'Check eligibility' }).click()
  await page.getByRole('button', { name: 'View assessment audit' }).click()
  const audit = page.getByRole('region', { name: 'Assessment audit' })
  await expect(audit.getByText('refund-evidence-v1')).toBeVisible()
  await expect(audit.getByText('Correlation ID')).toBeVisible()
})
