import { expect, test, type Page } from '@playwright/test'

async function signIn(page: Page, username: string) {
  await page.goto('/')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill('opspilot-demo')
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test('front desk sees the synthetic eligibility preview in British English', async ({ page }) => {
  await signIn(page, 'staff.york')
  await expect(page.locator('html')).toHaveAttribute('lang', 'en-GB')
  await expect(page.getByText('Fixture-only decision preview.', { exact: false })).toBeVisible()
  await page.getByLabel('Reservation reference').fill('DEMO-FLEX')
  await page.getByRole('button', { name: 'Check eligibility' }).click()
  await expect(page.getByRole('heading', { name: 'Eligible for a standard refund' })).toBeVisible()
})

test('staff from another property cannot see the reservation', async ({ page }) => {
  await signIn(page, 'staff.bath')
  await page.getByLabel('Reservation reference').fill('DEMO-FLEX')
  await page.getByRole('button', { name: 'Check eligibility' }).click()
  await expect(page.getByRole('alert')).toHaveText('This record is unavailable to you.')
})
