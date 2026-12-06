import { expect, test, type Page } from '@playwright/test'

async function signIn(page: Page, username: string) {
  await page.goto('/')
  await page.getByLabel('Username').fill(username)
  await page.getByLabel('Password').fill('opspilot-demo')
  await page.getByRole('button', { name: 'Sign in' }).click()
}

test('front desk sees the decision and opens the booked policy version', async ({ page }) => {
  await signIn(page, 'staff.york')
  await expect(page.locator('html')).toHaveAttribute('lang', 'en-GB')
  await page.getByLabel('Reservation reference').fill('DEMO-FLEX')
  await page.getByRole('button', { name: 'Check eligibility' }).click()
  await expect(page.getByRole('heading', { name: 'Eligible for a standard refund' })).toBeVisible()
  await page.getByRole('link', { name: /Standard refunds.*2026-v1/ }).click()
  await expect(page.getByText(/qualifies for a standard refund at least 48 hours/)).toBeVisible()
})

test('staff from another property cannot see the reservation', async ({ page }) => {
  await signIn(page, 'staff.bath')
  await page.getByLabel('Reservation reference').fill('DEMO-FLEX')
  await page.getByRole('button', { name: 'Check eligibility' }).click()
  await expect(page.getByRole('alert')).toHaveText('This record is unavailable to you.')
})
